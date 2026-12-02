"""Separate local WSO2 console: inspection, commands and release management only.
All integration extraction/mapping/delivery decisions execute in WSO2 MI.
"""
import csv,io,json,os,re,time
from pathlib import Path
from urllib.parse import urlparse
import httpx
from fastapi import FastAPI,HTTPException,Request,Query
from fastapi.responses import FileResponse,JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel,Field
from integrations.wso2 import manage
app=FastAPI(title='WSO2 Integration Workbench',version='1.0.0')
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1','testserver','wso2-console'])
BASE=Path(__file__).resolve().parent
EVIDENCE=Path(os.getenv('WSO2_EVIDENCE_DIR',str(BASE.parent/'integrations/wso2/evidence')))
SERVICES={'source':('WSO2_SOURCE_URL','http://127.0.0.1:8001'),'target':('WSO2_TARGET_URL','http://127.0.0.1:9084'),'mi':('WSO2_MI_URL','http://127.0.0.1:8290')}
@app.middleware('http')
async def protect(request:Request,call_next):
 if request.method in {'POST','PUT','PATCH','DELETE'}:
  if request.headers.get('x-lab-request')!='console':return JSONResponse({'detail':'Expected console action header'},403)
  origin=request.headers.get('origin')
  if origin and urlparse(origin).netloc!=request.headers.get('host'):return JSONResponse({'detail':'Cross-origin action blocked'},403)
 response=await call_next(request)
 response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff'
 response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
 return response

def call(service,method,path,auth=False,**kwargs):
 env,default=SERVICES[service];base=os.getenv(env,default).rstrip('/')
 try:
  with httpx.Client(timeout=320 if method=='POST' else 8,trust_env=False,follow_redirects=False) as c:
   headers=kwargs.pop('headers',{})
   if service=='mi':headers['X-Lab-Key']=os.getenv('WSO2_CONTROL_KEY','')
   if auth:
    prefix='WSO2_'+service.upper()+'_CLIENT_'
    r=c.post(base+'/oauth/token',data={'grant_type':'client_credentials','client_id':os.getenv(prefix+'ID',''),'client_secret':os.getenv(prefix+'SECRET','')})
    if r.status_code!=200:raise HTTPException(502,'Cannot authenticate to '+service)
    headers['Authorization']='Bearer '+r.json()['access_token']
    if service=='source':headers['X-Username']='wso2-console'
   return c.request(method,base+path,headers=headers,**kwargs)
 except httpx.RequestError:raise HTTPException(503,service+' unavailable or timed out. Inspect run evidence before retrying.')
def proxy(r):
 try:body=r.json()
 except ValueError:body={'detail':'Unexpected upstream response'}
 return JSONResponse(body,status_code=r.status_code if 200<=r.status_code<300 or 400<=r.status_code<600 else 502)
def files(folder,limit=100):
 items=[]
 for p in sorted((EVIDENCE/folder).glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:limit]:
  if p.is_symlink() or p.stat().st_size>2_000_000:continue
  try:items.append(json.loads(p.read_text()))
  except (ValueError,OSError):continue
 return items
@app.get('/')
def index():return FileResponse(BASE/'wso2.html')
@app.get('/assets/{name}')
def asset(name:str):
 if name not in {'wso2.js','wso2.css'}:raise HTTPException(404)
 return FileResponse(BASE/name)
@app.get('/api/status')
def status():
 data={'services':{}}
 for s in SERVICES:
  try:r=call(s,'GET','/wso2/health' if s=='mi' else '/health');data['services'][s]='UP' if r.status_code==200 else 'DOWN'
  except HTTPException:data['services'][s]='DOWN'
 for key,path in [('control','/wso2/control'),('version','/wso2/version')]:
  try:data[key]=call('mi','GET',path).json()
  except Exception:data[key]={}
 return data
@app.get('/api/employees')
def employees(offset:int=Query(0,ge=0),status:str=Query('ALL',pattern='^(ALL|PENDING|SYNCED|FAILED)$')):
 return proxy(call('source','GET',f'/employees?limit=20&offset={offset}'+('' if status=='ALL' else '&sync_status='+status),True))
@app.get('/api/attendance')
def attendance():
 p=call('mi','GET','/wso2/version')
 if p.status_code!=200:raise HTTPException(503,'Runtime profile unavailable')
 limit=p.json().get('batch_limit')
 if type(limit) is not int or not 1<=limit<=1000:raise HTTPException(503,'Runtime batch limit unavailable')
 r=call('source','GET',f'/attendance/pending.csv?limit={limit}',True)
 if r.status_code!=200:return proxy(r)
 if 'text/csv' not in r.headers.get('content-type',''):raise HTTPException(502,'Expected source CSV')
 rows=list(csv.DictReader(io.StringIO(r.text)))
 total=int(r.headers['X-Total-Count']);pending=int(r.headers['X-Pending-Count'])
 return {'source_total':total,'pending':pending,'unchanged':total-pending,'configured_limit':limit,'selected':len(rows),'rows':rows[:8]}
@app.post('/api/employees/{record_id}/sync')
def sync(record_id:int):
 if not 0<record_id<=9999999999:raise HTTPException(400,'Invalid employee ID')
 return proxy(call('mi','POST',f'/wso2/employees/{record_id}/sync',json={}))
@app.post('/api/attendance/run')
def batch(recovery_id:int|None=Query(None,gt=0,le=9999999999)):
 return proxy(call('mi','POST','/wso2/attendance/run',json={},headers={'X-Recovery-Id':str(recovery_id)} if recovery_id else {}))
class Control(BaseModel):command:str=Field(pattern='^(enable|disable|drain|resume)$')
@app.post('/api/control')
def control(body:Control):return proxy(call('mi','POST','/wso2/control',json=body.model_dump()))
@app.get('/api/runs')
def runs():return {'runs':files('runs')}
@app.get('/api/evidence/{run_id}')
def evidence(run_id:str):
 if not re.fullmatch(r'[a-f0-9-]{36}',run_id):raise HTTPException(400,'Invalid run ID')
 path=EVIDENCE/'runs'/(run_id+'.json')
 if not path.is_file() or path.is_symlink():raise HTTPException(404,'Run not found')
 captures={}
 for p in sorted((EVIDENCE/'payloads'/run_id).glob('*')):
  if p.is_file() and not p.is_symlink() and p.stat().st_size<=1_048_576:captures[p.name]=p.read_text()
 events=[r for r in files('events',10000) if r.get('run_id')==run_id]
 return {'report':json.loads(path.read_text()),'payloads':captures,'events':sorted(events,key=lambda r:r['time'])}
@app.get('/api/logs')
def logs():return {'events':files('events',300)}
@app.get('/api/failures')
def failures():return {'records':files('dead-letter',500)}
@app.get('/api/notifications')
def notifications():
 receipts={r['run_id']:r for r in files('notifications',500)}
 return {'notifications':[dict(r,delivery=receipts.get(r['run_id'],{'status':'QUEUED'})) for r in files('outbox',500)]}
@app.get('/api/changes')
def changes():return {'changes':files('changes',100)}
@app.post('/api/changes/{action}')
def change(action:str):
 if action not in {'baseline','v1','v2'}:raise HTTPException(404)
 try:return manage.baseline(11) if action=='baseline' else manage.deploy(action)
 except (RuntimeError,httpx.HTTPError,OSError,ValueError) as exc:raise HTTPException(409,str(exc))
@app.get('/api/target/{kind}/{record_id}')
def target(kind:str,record_id:int):
 if kind not in {'employees','attendance'} or record_id<=0:raise HTTPException(400)
 return proxy(call('target','GET',f'/registry/{kind}/{record_id}',True))

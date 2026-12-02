"""Repeatable live acceptance checks. Creates synthetic test records; never resets data.
Run from project root with WSO2_* credentials set (or use wso2_launcher.py verify).
"""
import json,os,time,uuid
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree as ET
import httpx
from integrations.wso2 import manage
ROOT=Path(__file__).resolve().parent
EVIDENCE=Path(os.getenv('WSO2_EVIDENCE_DIR',str(ROOT/'evidence')))
def main():
 checks=[]
 def check(name,passed,detail=''):
  checks.append({'name':name,'status':'PASS' if passed else 'FAIL','detail':detail})
  print(checks[-1]['status'],name,flush=True)
  if not passed:raise AssertionError(name+': '+str(detail))
 def client(service):
  default='http://127.0.0.1:8001' if service=='source' else 'http://127.0.0.1:9084'
  c=httpx.Client(base_url=os.getenv('WSO2_'+service.upper()+'_URL',default),timeout=30,trust_env=False)
  p='WSO2_'+service.upper()+'_CLIENT_';r=c.post('/oauth/token',data={'grant_type':'client_credentials','client_id':os.getenv(p+'ID',''),'client_secret':os.getenv(p+'SECRET','')});r.raise_for_status()
  c.headers['Authorization']='Bearer '+r.json()['access_token']
  if service=='source':c.headers['X-Username']='wso2-acceptance'
  return c
 try:
  with manage.client() as mi,closing(client('source')) as source,closing(client('target')) as target:
   check('WSO2 runtime healthy',mi.get('/wso2/health').json()['status']=='UP')
   unauth=httpx.get(str(mi.base_url).rstrip('/')+'/wso2/control',trust_env=False)
   check('Control endpoint protected',unauth.status_code==401)
   mi.post('/wso2/control',json={'command':'disable'}).raise_for_status()
   check('Invalid IDs rejected',mi.post('/wso2/employees/0/sync',json={}).status_code==400)
   created=source.post('/employees',json={'full_name':'Acceptance & XML <test>','email':f'verify.{uuid.uuid4().hex}@mockcorp.example','department_id':1,'designation':'Engineer','status':'ACTIVE'})
   created.raise_for_status();emp=created.json()['data'];eid=emp['id']
   first=mi.post(f'/wso2/employees/{eid}/sync',json={}).json()
   check('POC1 delivery and readback',first['status']=='SUCCESS',first.get('run_id'))
   payload=EVIDENCE/'payloads'/first['run_id']/'outbound.xml'
   check('XML escaping preserves source text',ET.fromstring(payload.read_text()).findtext('FullName')==emp['full_name'])
   second=mi.post(f'/wso2/employees/{eid}/sync',json={}).json()
   check('Duplicate is already applied',second['results'][0]['delivery']=='ALREADY_APPLIED',second['run_id'])
   source.patch(f'/employees/{eid}',json={'designation':'Conflicting role'}).raise_for_status()
   conflict=mi.post(f'/wso2/employees/{eid}/sync',json={}).json()
   check('Conflicting data rejected',conflict['status']=='FAILED' and conflict['results'][0]['http_status']==409,conflict['run_id'])
   source.patch(f'/employees/{eid}',json={'designation':'Engineer'}).raise_for_status()
   recovery=mi.post(f'/wso2/employees/{eid}/sync',json={}).json()
   check('Employee recovery',recovery['status']=='SUCCESS',recovery['run_id'])
   check('Recovered record removed from dead letter',not (EVIDENCE/'dead-letter'/f'employee-{eid}.json').exists())
   a=source.post('/attendance',json={'employee_id':eid,'work_date':'2026-11-30','login_time':'09:00:00','logout_time':'17:00:00'})
   a.raise_for_status();aid=a.json()['data']['id']
   batch=mi.post('/wso2/attendance/run',json={},headers={'X-Recovery-Id':str(aid)}).json()
   check('POC2 CSV extraction and checkpoint',batch['status']=='SUCCESS' and batch['summary']['created']==1,batch['run_id'])
   check('Acknowledged attendance no longer pending',source.get('/attendance/pending.csv',params={'attendance_id':aid}).text.count('\n')==1)
   if manage.version(mi)!='v1':manage.deploy('v1')
   before=manage.baseline(11);changed=manage.deploy('v2');rolled=manage.deploy('v1')
   check('POC4 v2 verified',changed['status']=='VERIFIED',changed['change_id'])
   check('POC4 rollback verified',rolled['status']=='VERIFIED',rolled['change_id'])
   check('Rollback preserves destination enrichment',rolled['verification']['readback']['EmployeeCode']=='EMP-11')
 finally:
  EVIDENCE.mkdir(parents=True,exist_ok=True)
  path=EVIDENCE/('acceptance-'+time.strftime('%Y%m%d-%H%M%S')+'.json');path.write_text(json.dumps({'checks':checks,'time':time.time()},indent=2))
  print('Acceptance evidence:',path)
if __name__=='__main__':main()

"""POC 4: evidence-backed contract deployment with drain, verification and rollback."""
from pathlib import Path
import argparse,contextlib,difflib,hashlib,json,os,time,uuid
import httpx
ROOT=Path(__file__).resolve().parent
EVIDENCE=Path(os.getenv('WSO2_EVIDENCE_DIR',str(ROOT/'evidence')))
ACTIVE=Path(os.getenv('WSO2_ACTIVE_CONTRACT',str(ROOT/'synapse-configs/default/sequences/wso2-employee-contract.xml')))
def atomic(path,text):
 path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp');temp.write_text(text,encoding='utf-8');temp.replace(path)
def client():
 key=os.getenv('WSO2_CONTROL_KEY','')
 if not key:raise RuntimeError('WSO2_CONTROL_KEY is required')
 return httpx.Client(base_url=os.getenv('WSO2_MI_URL','http://127.0.0.1:8290'),headers={'X-Lab-Key':key},timeout=300,trust_env=False)
def checked(c,method,path,**kwargs):
 r=c.request(method,path,**kwargs);r.raise_for_status();return r.json()
LIMITS={'v1':50,'v2':150}
def runtime_profile(c):return checked(c,'GET','/wso2/version')
def version(c):return runtime_profile(c)['contract']
def profile_matches(c,wanted):
 p=runtime_profile(c);return p.get('contract')==wanted and p.get('batch_limit')==LIMITS[wanted]
def wait_version(c,wanted):
 deadline=time.monotonic()+40
 while time.monotonic()<deadline:
  try:
   if profile_matches(c,wanted):return
  except (httpx.HTTPError,ValueError,KeyError):pass
  time.sleep(.5)
 raise RuntimeError('WSO2 did not load contract '+wanted)
def snapshot(c,employee_id):
 result=checked(c,'POST',f'/wso2/employees/{employee_id}/sync',json={})
 if result.get('status')!='SUCCESS':raise RuntimeError('Verification sync did not succeed')
 run=result['run_id'];payloads=EVIDENCE/'payloads'/run
 return {'run_id':run,'employee_id':employee_id,'contract':result['contract'],'outbound_xml':(payloads/'outbound.xml').read_text(),'readback':json.loads((payloads/'readback.json').read_text()),'source':json.loads((payloads/'source.json').read_text())['data'],'result':result}
@contextlib.contextmanager
def lock():
 EVIDENCE.mkdir(parents=True,exist_ok=True);path=EVIDENCE/'.change.lock'
 try:fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
 except FileExistsError:raise RuntimeError('Another change is running. If a previous process crashed, inspect runtime maintenance status before removing .change.lock.')
 try:os.close(fd);yield
 finally:path.unlink(missing_ok=True)
def baseline(employee_id=11):
 with lock(),client() as c:
  if not profile_matches(c,'v1'):raise RuntimeError('Deploy v1 (50 records) before capturing the baseline')
  data=snapshot(c,employee_id);data['captured_at']=time.time();data['batch_limit']=LIMITS['v1'];data['artifact_sha256']=hashlib.sha256(ACTIVE.read_bytes()).hexdigest()
  atomic(EVIDENCE/'changes/baseline.json',json.dumps(data,indent=2));atomic(EVIDENCE/'changes'/('baseline-'+data['run_id']+'.json'),json.dumps(data,indent=2));return data
def deploy(wanted):
 if wanted not in ('v1','v2'):raise ValueError('Unknown version')
 with lock(),client() as c:
  before=version(c)
  if before==wanted and profile_matches(c,wanted):return {'status':'UNCHANGED','contract':before,'batch_limit':LIMITS[wanted]}
  baseline_path=EVIDENCE/'changes/baseline.json'
  if not baseline_path.exists():raise RuntimeError('Capture successful v1 baseline evidence first')
  base=json.loads(baseline_path.read_text());employee_id=base['employee_id']
  previous=ACTIVE.read_text();candidate=(ROOT/'versions'/f'employee-contract-{wanted}.xml').read_text()
  record={'change_id':str(uuid.uuid4()),'from':before,'to':wanted,'baseline_run':base['run_id'],'before_batch_limit':runtime_profile(c).get('batch_limit'),'after_batch_limit':LIMITS[wanted],'started_at':time.time(),'before_sha256':hashlib.sha256(previous.encode()).hexdigest(),'after_sha256':hashlib.sha256(candidate.encode()).hexdigest(),'diff':''.join(difflib.unified_diff(previous.splitlines(True),candidate.splitlines(True),fromfile=before,tofile=wanted))}
  success=False
  checked(c,'POST','/wso2/control',json={'command':'drain'})
  try:
   deadline=time.monotonic()+300
   while checked(c,'GET','/wso2/control')['active_run']:
    if time.monotonic()>deadline:raise RuntimeError('Active run did not drain; deployment not attempted')
    time.sleep(.5)
   atomic(ACTIVE,candidate);wait_version(c,wanted)
   checked(c,'POST','/wso2/control',json={'command':'resume'})
   after=snapshot(c,employee_id)
   keys=['id','full_name','email','department_name','designation','status']
   if any(after['source'][k]!=base['source'][k] for k in keys):raise RuntimeError('Business data changed since baseline; recapture before comparing')
   if wanted=='v2' and '<EmployeeCode>EMP-'+str(employee_id)+'</EmployeeCode>' not in after['outbound_xml']:raise RuntimeError('v2 field missing from actual outbound XML')
   if wanted=='v1' and 'EmployeeCode>' in after['outbound_xml']:raise RuntimeError('Rollback output still includes v2 field')
   after['batch_limit']=runtime_profile(c)['batch_limit'];record.update(status='VERIFIED',verification=after,elapsed_seconds=round(time.time()-record['started_at'],3));success=True
  except Exception as exc:
   checked(c,'POST','/wso2/control',json={'command':'drain'})
   try:
    deadline=time.monotonic()+300
    while checked(c,'GET','/wso2/control')['active_run']:
     if time.monotonic()>deadline:raise RuntimeError('Cannot roll back while a run is active')
     time.sleep(.5)
    atomic(ACTIVE,previous);wait_version(c,before);checked(c,'POST','/wso2/control',json={'command':'resume'});rollback='RESTORED'
   except Exception:rollback='REQUIRES_OPERATOR_REVIEW_RUNTIME_DRAINED'
   record.update(status='FAILED',reason=str(exc),automatic_rollback=rollback)
  finally:
   record['completed_at']=time.time();atomic(EVIDENCE/'changes'/(record['change_id']+'.json'),json.dumps(record,indent=2))
  if not success:raise RuntimeError(json.dumps(record))
  return record
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['baseline','v1','v2']);p.add_argument('--employee-id',type=int,default=11);a=p.parse_args()
 print(json.dumps(baseline(a.employee_id) if a.action=='baseline' else deploy(a.action),indent=2))

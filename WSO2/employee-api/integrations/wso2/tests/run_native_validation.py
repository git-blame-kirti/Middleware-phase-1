"""Clean native-runtime acceptance. All services run in one network namespace."""
import os,sys,json,time,signal,subprocess,threading,hashlib,shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree as ET
import httpx,psycopg2
import argparse
parser=argparse.ArgumentParser();parser.add_argument('--tools-root',required=True,type=Path);parser.add_argument('--browser',action='store_true',help='Also launch Chromium; requires local Unix-socket permission');args=parser.parse_args()
T=args.tools_root.resolve()
ROOT=Path(__file__).resolve().parents[3];OUT=ROOT/'integrations/wso2/verification';OUT.mkdir(exist_ok=True)
EVIDENCE=OUT/'evidence';EVIDENCE.mkdir(exist_ok=True)
os.chdir(ROOT);sys.path.insert(0,str(ROOT));children=[];checks=[]
env=os.environ.copy();env.update(JAVA_HOME=str(T/'jdk-21.0.13.1+2'),DATABASE_URL='postgresql+psycopg2://hr_user@127.0.0.1:55433/hr_db',CLIENT_ID='wso2-test-source',CLIENT_SECRET='synthetic-test-source-secret',LAB_TARGET_CLIENT_ID='wso2-test-target',LAB_TARGET_CLIENT_SECRET='synthetic-test-target-secret',LAB_TARGET_DB=str(T/'destination.sqlite3'),WSO2_SOURCE_URL='http://127.0.0.1:8001',WSO2_TARGET_URL='http://127.0.0.1:9084',WSO2_MI_URL='http://127.0.0.1:8290',WSO2_CONTROL_KEY='synthetic-local-test-control-key',WSO2_EVIDENCE_DIR=str(EVIDENCE),WSO2_ACTIVE_CONTRACT=str(T/'wso2mi-4.5.0/repository/deployment/server/synapse-configs/default/sequences/wso2-employee-contract.xml'))
env.update(WSO2_SOURCE_CLIENT_ID=env['CLIENT_ID'],WSO2_SOURCE_CLIENT_SECRET=env['CLIENT_SECRET'],WSO2_TARGET_CLIENT_ID=env['LAB_TARGET_CLIENT_ID'],WSO2_TARGET_CLIENT_SECRET=env['LAB_TARGET_CLIENT_SECRET'])
env['LAB_SEEDED_INCIDENTS']=json.dumps([dict(kind=k,record_id=i,status=s,count=n) for k,ids in [('employees',[12,13,14,15]),('attendance',[2,3,4,5])] for i,s,n in zip(ids,[503,401,422,503],[2,1,1,3])]);os.environ.update(env)
def start(args,log,environment=None):
 p=subprocess.Popen(args,stdout=open(T/log,'w'),stderr=subprocess.STDOUT,env=environment or env,start_new_session=True);children.append(p);return p
def stop(p):
 if p.poll() is None:os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=20)
def ready(url):
 for _ in range(150):
  try:
   if httpx.get(url,trust_env=False,timeout=1).status_code==200:return
  except Exception:pass
  time.sleep(.2)
 raise RuntimeError('Service not ready: '+url)
def check(name,condition,detail=None):
 row={'name':name,'status':'PASS' if condition else 'FAIL'}
 if detail is not None:row['detail']=detail
 checks.append(row);(OUT/'native-results.json').write_text(json.dumps({'checks':checks,'time':time.time()},indent=2))
 print(row['status'],name,flush=True)
 if not condition:raise AssertionError(name)
def token(service):
 url=env['WSO2_'+service.upper()+'_URL'];prefix='WSO2_'+service.upper()+'_CLIENT_'
 r=httpx.post(url+'/oauth/token',data={'grant_type':'client_credentials','client_id':env[prefix+'ID'],'client_secret':env[prefix+'SECRET']},trust_env=False);r.raise_for_status();return r.json()['access_token']
try:
 subprocess.run([str(T/'pg/usr/lib/postgresql/17/bin/initdb'),'-D',str(T/'pgdata'),'-A','trust','-U','hr_user','--no-locale','-E','UTF8'],stdout=open(T/'initdb.log','w'),check=True)
 pg=start([str(T/'pg/usr/lib/postgresql/17/bin/postgres'),'-D',str(T/'pgdata'),'-p','55433','-h','127.0.0.1','-c','unix_socket_directories='],'postgres.log')
 for _ in range(60):
  try:db=psycopg2.connect('postgresql://hr_user@127.0.0.1:55433/postgres');break
  except Exception:time.sleep(.2)
 db.autocommit=True
 with db.cursor() as cur:cur.execute('CREATE DATABASE hr_db')
 db.close();db=psycopg2.connect('postgresql://hr_user@127.0.0.1:55433/hr_db')
 with db.cursor() as cur:cur.execute((ROOT/'init.sql').read_text())
 db.commit();subprocess.run([sys.executable,'seed.py','--no-batch-file'],env=env,check=True)
 source=start([sys.executable,'-m','uvicorn','main:app','--host','127.0.0.1','--port','8001'],'source.log')
 target=start([sys.executable,'-m','uvicorn','destination.fault_target:app','--host','127.0.0.1','--port','9084'],'target.log')
 mi=start(['bash',str(T/'wso2mi-4.5.0/bin/micro-integrator.sh')],'mi.log')
 mail=start([str(T/'mailpit/mailpit'),'--listen','127.0.0.1:8026','--smtp','127.0.0.1:1025'],'mail.log')
 console=start([sys.executable,'-m','uvicorn','frontend.wso2_console:app','--host','127.0.0.1','--port','5174'],'console.log')
 for u in ['http://127.0.0.1:8001/health','http://127.0.0.1:9084/health','http://127.0.0.1:8290/wso2/health','http://127.0.0.1:5174/','http://127.0.0.1:8026/']:ready(u)
 c=httpx.Client(base_url=env['WSO2_MI_URL'],headers={'X-Lab-Key':env['WSO2_CONTROL_KEY']},timeout=320,trust_env=False)
 s=httpx.Client(base_url=env['WSO2_SOURCE_URL'],headers={'Authorization':'Bearer '+token('source'),'X-Username':'wso2-test'},timeout=30,trust_env=False)
 check('Startup does not run a batch',not list((EVIDENCE/'runs').glob('*.json')) and c.get('/wso2/control').json()['enabled'] is False)
 check('Operator API rejects unauthenticated requests',httpx.get(env['WSO2_MI_URL']+'/wso2/control',trust_env=False).status_code==401)
 check('Invalid employee ID rejected',c.post('/wso2/employees/0/sync',json={}).status_code==400)
 check('Invalid recovery ID rejected',c.post('/wso2/attendance/run',json={},headers={'X-Recovery-Id':'../1'}).status_code==400)
 r=c.post('/wso2/employees/11/sync',json={});d=r.json();check('Employee end-to-end sync',d['status']=='SUCCESS',d['run_id'])
 check('Response does not expose control key','x-lab-key' not in r.headers)
 check('Evidence is readable by the shared group',bool((EVIDENCE/'runs'/(d['run_id']+'.json')).stat().st_mode & 0o040))
 d=c.post('/wso2/employees/11/sync',json={}).json();check('Duplicate employee safely replayed',d['results'][0]['delivery']=='ALREADY_APPLIED',d['run_id'])
 for i,status,attempts in [(12,'SUCCESS',3),(13,'SUCCESS',2),(14,'FAILED',1),(15,'FAILED',3)]:
  d=c.post(f'/wso2/employees/{i}/sync',json={}).json();events=[json.loads(p.read_text()) for p in (EVIDENCE/'events').glob('*.json')];events=[e for e in events if e['run_id']==d['run_id'] and e['stage']=='TARGET_POST']
  check(f'Employee incident {i}: {status}, {attempts} attempts',d['status']==status and len(events)==attempts,{'run_id':d['run_id'],'http_codes':[e['http_status'] for e in sorted(events,key=lambda e:e['attempt'])]})
 for i in [14,15]:
  d=c.post(f'/wso2/employees/{i}/sync',json={}).json();check(f'Employee {i} recovers and clears dead letter',d['status']=='SUCCESS' and not (EVIDENCE/'dead-letter'/f'employee-{i}.json').exists(),d['run_id'])
 d=c.post('/wso2/attendance/run',json={}).json();check('50-row batch isolates bad rows',d['summary']==dict(extracted=50,processed=50,created=48,updated=0,already_applied=0,rejected=1,conflicts=0,failed=1),{'run_id':d['run_id'],'summary':d['summary']})
 for i in [4,5]:
  d=c.post('/wso2/attendance/run',json={},headers={'X-Recovery-Id':str(i)}).json();check(f'Attendance {i} targeted recovery',d['status']=='SUCCESS' and d['summary']['created']==1,d['run_id'])
 with db.cursor() as cur:cur.execute('UPDATE attendance_logs SET acked_version=0 WHERE id=1')
 db.commit();d=c.post('/wso2/attendance/run',json={},headers={'X-Recovery-Id':'1'}).json();check('Lost source acknowledgement safely replayed',d['summary']['already_applied']==1,d['run_id'])
 with db.cursor() as cur:cur.execute("UPDATE attendance_logs SET logout_time=logout_time+interval '1 minute' WHERE id=1")
 db.commit();d=c.post('/wso2/attendance/run',json={},headers={'X-Recovery-Id':'1'}).json();check('New source version updates existing attendance',d['summary']['updated']==1,d['run_id'])
 stop(target);d=c.post('/wso2/employees/16/sync',json={}).json();events=[json.loads(p.read_text()) for p in (EVIDENCE/'events').glob('*.json')];events=[e for e in events if e['run_id']==d['run_id'] and e['stage']=='TARGET_POST'];check('Connection outage receives three attempts',len(events)==3 and all(e['http_status']==503 for e in events),d['run_id'])
 target=start([sys.executable,'-m','uvicorn','destination.fault_target:app','--host','127.0.0.1','--port','9084'],'target.log');ready('http://127.0.0.1:9084/health');d=c.post('/wso2/employees/16/sync',json={}).json();check('Restored service recovers',d['status']=='SUCCESS',d['run_id'])
 with ThreadPoolExecutor(max_workers=2) as pool:
  a=pool.submit(c.post,'/wso2/employees/12/sync',json={});time.sleep(.05);b=pool.submit(c.post,'/wso2/attendance/run',json={});codes=[a.result().status_code,b.result().status_code]
 check('Simultaneous runs cannot overlap',sorted(codes)==[200,409],codes)
 from integrations.wso2 import verify_live
 verify_live.main()
 check('Repeatable acceptance suite passes',True)
 # Scheduling is tested at its configured 300-second cadence while browser/unit checks execute.
 initial={p.name for p in (EVIDENCE/'runs').glob('*.json')};started=time.time();c.post('/wso2/control',json={'command':'enable'}).raise_for_status()
 from integrations.wso2 import notifier
 notifier.dispatch_once();total=httpx.get('http://127.0.0.1:8026/api/v1/messages',trust_env=False).json()['total'];check('Queued notifications reach actual SMTP inbox',total>=3,{'captured_messages':total})
 if args.browser:
  from playwright.sync_api import sync_playwright
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path=str(T/'chrome/usr/lib/chromium/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
   page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto('http://127.0.0.1:5174/');page.wait_for_selector('.health .badge.good');page.screenshot(path=str(OUT/'console-overview.png'),full_page=True)
   for view in ['employee','batch','operations','changes']:
    page.locator('.nav[data-view="'+view+'"]').click();page.wait_for_timeout(600);assert page.locator('#'+view).is_visible();page.screenshot(path=str(OUT/('console-'+view+'.png')),full_page=True)
   page.locator('.nav[data-view="employee"]').click();page.locator('#employee-id').fill('11');page.locator('#sync').click();page.wait_for_selector('#employee-result .result');page.locator('#employee-result button').click();page.wait_for_selector('#evidence-dialog[open]');page.screenshot(path=str(OUT/'console-evidence.png'));page.locator('#close-evidence').click()
   page.set_viewport_size({'width':390,'height':844});page.locator('.nav[data-view="overview"]').click();page.wait_for_timeout(500);page.screenshot(path=str(OUT/'console-mobile.png'),full_page=True)
   check('Five console pages and evidence dialog work',not errors,errors)
   check('Mobile page has no horizontal overflow',page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
   browser.close()
 # Existing source tests use a separate hr_test database and the original synthetic credentials.
 regression_env=env.copy();regression_env.update(CLIENT_ID='mweval',CLIENT_SECRET='secret',LAB_TARGET_CLIENT_ID='lab-destination',LAB_TARGET_CLIENT_SECRET='lab-destination-secret',PYTHONPATH=str(ROOT))
 r=subprocess.run([sys.executable,'-m','pytest','-q','tests','destination/tests','change_management/tests','frontend/tests','integrations/wso2/tests','--import-mode=importlib'],env=regression_env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT);(OUT/'python-test-results.txt').write_text(r.stdout);check('Python regression suite passes',r.returncode==0,r.stdout.splitlines()[-1])
 r=subprocess.run(['node','integrations/wso2/tests/test_flows.js'],text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT);(OUT/'javascript-test-results.txt').write_text(r.stdout);check('JavaScript contract suite passes',r.returncode==0,r.stdout.splitlines()[-1])
 scheduled=None
 while time.time()-started<315:
  for path in (EVIDENCE/'runs').glob('*.json'):
   if path.name in initial:continue
   report=json.loads(path.read_text())
   if report.get('trigger')=='SCHEDULED' and report.get('completed_at'):scheduled=report;break
  if scheduled:break
  time.sleep(1)
 c.post('/wso2/control',json={'command':'disable'}).raise_for_status();check('Native 300-second scheduler completes a batch',scheduled is not None and scheduled.get('status')=='SUCCESS' and scheduled.get('summary',{}).get('processed')==50,{'run_id':scheduled['run_id'],'summary':scheduled['summary']} if scheduled else None)
 notifier.dispatch_once()
 stop(mi);mi=start(['bash',str(T/'wso2mi-4.5.0/bin/micro-integrator.sh')],'mi-restart.log');ready('http://127.0.0.1:8290/wso2/health');check('Restart retains evidence and resets scheduler disabled',not c.get('/wso2/control').json()['enabled'] and len(list((EVIDENCE/'runs').glob('*.json')))>10)
 (OUT/'environment.json').write_text(json.dumps({'runtime':'WSO2 MI 4.5.0','jdk':'Temurin 21.0.13.1','postgresql':'17.12 (native test); Compose pins 16','python':sys.version.split()[0],'mailpit':'1.34.0','mode':'Native isolated Linux services, not Docker','completed_at':time.time()},indent=2))
 print('ALL FINAL CHECKS PASSED',flush=True)
finally:
 for p in reversed(children):
  try:stop(p)
  except Exception:pass
 for log in ['mi.log','mi-restart.log']:
  if (T/log).exists():shutil.copy2(T/log,OUT/log)

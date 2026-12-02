"""Cross-platform Docker launcher. Never deletes data and never triggers a sync."""
import argparse,json,os,subprocess,sys,time,urllib.request,webbrowser
from pathlib import Path
ROOT=Path(__file__).resolve().parent
COMPOSE=['docker','compose','--env-file',str(ROOT/'.env.wso2'),'-f',str(ROOT/'docker-compose.wso2.yml')]
def run(args,**kw):return subprocess.run(args,cwd=ROOT,check=True,**kw)
def load_env():
 for line in (ROOT/'.env.wso2').read_text().splitlines():
  if line and not line.startswith('#'):
   key,value=line.split('=',1);os.environ[key]=value

def main():
 p=argparse.ArgumentParser();p.add_argument('action',nargs='?',default='start',choices=['start','stop','status','logs','verify','rearm']);a=p.parse_args()
 if a.action=='start':
  run([sys.executable,'integrations/wso2/setup.py'])
  run(['docker','info'],stdout=subprocess.DEVNULL)
  run(COMPOSE+['config','--quiet'])
  run(COMPOSE+['up','-d','--build'])
  opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
  for _ in range(120):
   try:
    with opener.open('http://127.0.0.1:5174/api/status',timeout=5) as r:state=json.load(r)
    if all(v=='UP' for v in state['services'].values()):
     print('\nWSO2 is ready: http://localhost:5174\nNotification inbox: http://localhost:8026\nScheduling is disabled on MI startup. Your first run is manual.');webbrowser.open('http://localhost:5174');return
   except Exception:pass
   time.sleep(2)
  raise RuntimeError('Readiness timed out. Run: python wso2_launcher.py logs')
 if not (ROOT/'.env.wso2').exists():raise RuntimeError('Run start first to create local configuration')
 if a.action=='stop':run(COMPOSE+['down']);print('WSO2 stopped. All database and evidence data retained.')
 elif a.action=='status':run(COMPOSE+['ps'])
 elif a.action=='logs':run(COMPOSE+['logs','--tail','120'])
 elif a.action=='rearm':run(COMPOSE+['restart','wso2-target']);print('Destination incident counters reset. Business records retained.')
 elif a.action=='verify':
  load_env();os.environ.update(WSO2_SOURCE_URL='http://127.0.0.1:8001',WSO2_TARGET_URL='http://127.0.0.1:9084',WSO2_MI_URL='http://127.0.0.1:8290')
  run([sys.executable,'-m','integrations.wso2.verify_live'])
if __name__=='__main__':
 try:main()
 except (RuntimeError,OSError,subprocess.CalledProcessError) as exc:print('WSO2 launcher:',exc,file=sys.stderr);sys.exit(1)

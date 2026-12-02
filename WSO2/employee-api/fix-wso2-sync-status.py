"""Host-side maintenance wrapper; run from WSO2 project root with Python 3."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
COMPOSE = ['docker','compose','--env-file',str(ROOT/'.env.wso2'),'-f',str(ROOT/'docker-compose.wso2.yml')]


def main():
    p = argparse.ArgumentParser(); p.add_argument('--apply', action='store_true'); args = p.parse_args()
    env = os.environ.copy()
    for line in (ROOT/'.env.wso2').read_text().splitlines():
        if line.strip() and not line.startswith('#'):
            key, value = line.split('=', 1); env[key] = value
    env['WSO2_TARGET_URL'] = 'http://wso2-target:9084'
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def control(command=None):
        req = urllib.request.Request('http://127.0.0.1:8290/wso2/control',
            data=json.dumps({'command':command}).encode() if command else None,
            headers={'X-Lab-Key':env['WSO2_CONTROL_KEY'], 'Content-Type':'application/json'})
        with opener.open(req, timeout=15) as response: return json.load(response)
    def compose(*args):
        subprocess.run(COMPOSE+list(args),cwd=ROOT,env=env,check=True)
    # Build before entering maintenance; this does not recreate any running service.
    compose('build','wso2-seed')
    lock = ROOT/'integrations/wso2/evidence/.change.lock'
    fd = os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600); os.close(fd)
    drained = False
    try:
        state=control()
        if state.get('maintenance') is not False:
            raise RuntimeError('Runtime already in maintenance; resolve existing change before reconciliation')
        # Flag before request so even an ambiguous network timeout triggers recovery attempt.
        drained = True
        control('drain')
        deadline=time.monotonic()+300
        while True:
            state=control()
            if state.get('maintenance') is True and state.get('enabled') is False and state.get('active_run')=='': break
            if time.monotonic()>deadline: raise RuntimeError('Runtime did not drain; no reconciliation attempted')
            time.sleep(1)
        compose('run','--rm','--no-deps','-T','-e','WSO2_TARGET_URL','-e','WSO2_TARGET_CLIENT_ID','-e','WSO2_TARGET_CLIENT_SECRET',
                'wso2-seed','python','-m','integrations.wso2.reconcile_employees',*(['--apply'] if args.apply else []))
    finally:
        try:
            if drained:
                control('resume')
                print('Runtime resumed; automatic scheduling remains disabled.')
        finally:
            lock.unlink(missing_ok=True)

if __name__=='__main__': main()

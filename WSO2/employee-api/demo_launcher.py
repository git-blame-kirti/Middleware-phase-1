"""Windows local-demo launcher. Preserves existing databases and evidence."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CAMEL_DIR = ROOT / 'integrations' / 'camel'


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def wait_for(url, seconds=90):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with opener.open(url, timeout=2) as resp:
                if resp.status == 200:
                    return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError(f'Health check failed: {url}. Inspect the service terminal.')


def ensure_container(name, create_args=None):
    exists = subprocess.run(['docker', 'inspect', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if exists:
        run(['docker', 'start', name])
    elif create_args:
        run(create_args)
    else:
        raise RuntimeError(f'Existing {name} container not found. This launcher does not create or reset a source database.')


def main():
    if os.name != 'nt':
        raise RuntimeError('The double-click launcher is for Windows. Use the normal service commands on other operating systems.')
    if not shutil.which('docker') or not shutil.which('camel'):
        raise RuntimeError('Docker CLI and Camel CLI must already be installed and on PATH.')
    # Verify dependencies before launching anything.
    import fastapi, uvicorn, sqlalchemy, psycopg2, jwt, httpx, multipart  # noqa: F401
    occupied = [p for p in (8000, 9083, 8080, 5173) if listening(p)]
    if occupied:
        raise RuntimeError(f'Existing services on ports {occupied}. Stop the old Source, Destination, Camel and Frontend terminals once before launching.')
    run(['docker', 'info'], stdout=subprocess.DEVNULL)
    ensure_container('employee-db')
    for _ in range(30):
        if subprocess.run(['docker','exec','employee-db','pg_isready','-U','hr_user','-d','hr_db'], stdout=subprocess.DEVNULL).returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError('Source PostgreSQL is not ready.')
    # Existing project is already migrated; check rather than modifying data automatically.
    result = subprocess.check_output(['docker','exec','employee-db','psql','-U','hr_user','-d','hr_db','-Atc',"SELECT count(*) FROM information_schema.columns WHERE table_name='attendance_logs' AND column_name IN ('sync_version','acked_version','last_sync_attempt')"], text=True).strip()
    if result != '3':
        raise RuntimeError('Incremental schema missing. Apply the supplied delta.sql to the existing demo database first (see DEMO_GUIDE.md).')
    ensure_container('middleware-mailpit', ['docker','run','-d','--name','middleware-mailpit','-p','127.0.0.1:1025:1025','-p','127.0.0.1:8025:8025','axllent/mailpit'])
    if not listening(1025):
        for _ in range(20):
            if listening(1025): break
            time.sleep(1)
        else: raise RuntimeError('Mailpit SMTP port 1025 not ready.')
    wait_for('http://127.0.0.1:8025/', 30)
    env = os.environ.copy()
    # Defaults match the existing synthetic lab. Preserve explicitly supplied credentials.
    for k,v in {'LAB_SOURCE_CLIENT_ID':'mweval','LAB_SOURCE_CLIENT_SECRET':'secret','LAB_TARGET_CLIENT_ID':'lab-destination','LAB_TARGET_CLIENT_SECRET':'lab-destination-secret'}.items():
        env.setdefault(k,v)
    # Preconfigure incidents before the first transaction; the UI never chooses faults.
    from destination.fault_target import incident_plan
    def source_ids(sql):
        raw = subprocess.check_output(['docker','exec','employee-db','psql','-v','ON_ERROR_STOP=1','-U','hr_user','-d','hr_db','-Atc',sql], text=True)
        return [int(line) for line in raw.splitlines() if line.strip()]
    attendance_ids = source_ids("SELECT a.id FROM attendance_logs a JOIN employees e ON e.id=a.employee_id WHERE a.sync_version>a.acked_version ORDER BY a.last_sync_attempt NULLS FIRST,a.id LIMIT 5")
    employee_ids = source_ids("SELECT id FROM employees WHERE sync_status='PENDING' ORDER BY id LIMIT 5")
    rules = incident_plan(attendance_ids, employee_ids)
    if len(attendance_ids) < 5:
        print('WARNING: fewer than five pending attendance records; some seeded incidents will be unavailable.')
    if len(employee_ids) < 5:
        print('WARNING: fewer than five pending employees; some seeded incidents will be unavailable.')
    env['LAB_SEEDED_INCIDENTS'] = json.dumps(rules)
    print('Preconfigured synthetic incidents:', len(rules), '(no database changes).')
    procs=[]
    def launch(args, cwd, name):
        print('Starting '+name, flush=True)
        proc=subprocess.Popen(args, cwd=cwd, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
        procs.append(proc)
    try:
        launch([sys.executable,'-m','uvicorn','main:app','--host','127.0.0.1','--port','8000'],ROOT,'Source API')
        wait_for('http://127.0.0.1:8000/health')
        launch([sys.executable,'-m','uvicorn','destination.fault_target:app','--host','127.0.0.1','--port','9083'],ROOT,'Destination API (preconfigured synthetic incidents)')
        wait_for('http://127.0.0.1:9083/health')
        launch(['cmd.exe','/d','/c','camel run integration.camel.yaml attendance-batch.camel.yaml --profile=prod --port=8080'],CAMEL_DIR,'Apache Camel')
        wait_for('http://127.0.0.1:8080/health', 180)
        launch([sys.executable,'-m','uvicorn','frontend.console:app','--host','127.0.0.1','--port','5173'],ROOT,'Frontend')
        wait_for('http://127.0.0.1:5173/', 60)
        webbrowser.open('http://127.0.0.1:5173/')
        print('Ready. Keep the four service terminals open. Use the operational frontend; incidents are already configured.')
    except Exception:
        print('Startup incomplete. Inspect the service terminals; stop any partially started services before retrying.')
        raise


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'STARTUP ERROR: {exc}', file=sys.stderr)
        sys.exit(1)

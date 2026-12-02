import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from frontend import wso2_console as ui
@pytest.fixture
def client(tmp_path,monkeypatch):
 monkeypatch.setattr(ui,'EVIDENCE',tmp_path)
 return TestClient(ui.app)
def test_actions_require_origin_guard(client):
 assert client.post('/api/attendance/run',json={}).status_code==403
 assert client.post('/api/attendance/run',headers={'X-Lab-Request':'console','Origin':'https://attacker.example'},json={}).status_code==403
def test_host_guard(client):assert client.get('/',headers={'Host':'attacker.example'}).status_code==400
def test_csp_and_assets(client):
 r=client.get('/');assert r.status_code==200
 assert "script-src 'self'" in r.headers['content-security-policy']
 assert client.get('/assets/wso2.js').status_code==200
 assert client.get('/assets/unknown').status_code==404
def test_path_traversal_rejected(client):assert client.get('/api/evidence/not-a-run').status_code==400
def test_evidence_ignores_symlink(client,tmp_path):
 (tmp_path/'runs').mkdir();outside=tmp_path/'secret.json';outside.write_text('{"secret":"x"}')
 (tmp_path/'runs/link.json').symlink_to(outside)
 assert client.get('/api/runs').json()=={'runs':[]}
def test_run_report_preserves_partial_failure(client,monkeypatch):
 import httpx
 monkeypatch.setattr(ui,'call',lambda *a,**kw:httpx.Response(200,json={'status':'PARTIAL_FAILURE','summary':{'failed':1}}))
 assert client.post('/api/attendance/run',headers={'X-Lab-Request':'console'},json={}).json()['status']=='PARTIAL_FAILURE'
def test_unknown_release_and_invalid_control(client):
 h={'X-Lab-Request':'console'}
 assert client.post('/api/changes/v3',headers=h,json={}).status_code==404
 assert client.post('/api/control',headers=h,json={'command':'destroy'}).status_code==422

@pytest.mark.parametrize('limit',[50,150,600,1000])
def test_attendance_uses_runtime_profile(client,monkeypatch,limit):
 import httpx
 def fake(service,method,path,*args,**kwargs):
  if service=='mi':return httpx.Response(200,json={'contract':'v2','batch_limit':limit})
  assert path==f'/attendance/pending.csv?limit={limit}'
  return httpx.Response(200,text='attendance_id,source_version\n20,2\n',headers={'content-type':'text/csv','X-Total-Count':'1200','X-Pending-Count':'1'})
 monkeypatch.setattr(ui,'call',fake)
 r=client.get('/api/attendance');assert r.status_code==200;assert r.json()['configured_limit']==limit;assert r.json()['selected']==1

def test_attendance_rejects_missing_runtime_limit(client,monkeypatch):
 import httpx
 monkeypatch.setattr(ui,'call',lambda *a,**kw:httpx.Response(200,json={'contract':'v2'}))
 assert client.get('/api/attendance').status_code==503

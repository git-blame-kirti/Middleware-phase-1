import importlib.util, json
from pathlib import Path
from fastapi.testclient import TestClient
import httpx
spec=importlib.util.spec_from_file_location('lab_console',Path(__file__).resolve().parents[1]/'console.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def test_pending_preview(monkeypatch):
    monkeypatch.setattr(m,'token_headers',lambda _: {})
    def request(service,method,path,**kwargs):
        assert path=='/attendance/pending.csv?limit=100'
        return httpx.Response(200,text='attendance_id,source_version\n20,2\n',headers={'Content-Type':'text/csv','X-Total-Count':'1200','X-Pending-Count':'1'})
    monkeypatch.setattr(m,'request',request)
    r=TestClient(m.app).get('/ui/attendance').json()
    assert (r['total'],r['pending'],r['unchanged'])==(1,1,1199)

def test_event_allowlist(tmp_path,monkeypatch):
    monkeypatch.setattr(m,'EVIDENCE',tmp_path)
    p=tmp_path/'events';p.mkdir()
    (p/'sample.json').write_text(json.dumps({'run_id':'r1','kind':'EMPLOYEE','record_id':'14','stage':'TARGET_POST','status':'RETRYING','http_status':503,'attempt':1,'access_token':'secret'}))
    r=TestClient(m.app).get('/ui/logs').json()['events'][0]
    assert r['http_status']==503 and 'access_token' not in r


def test_no_fault_controls_in_operational_ui():
    c=TestClient(m.app)
    assert c.post('/ui/demo/fault',json={}).status_code==404
    html=c.get('/').text
    assert 'http://127.0.0.1:8025/' in html and 'target="_blank"' in html
    assert 'Run selected scenario' not in html and '/ui/demo/fault' not in html
    assert 'Run pending batch' in html and 'Synchronize through Camel' in html


def test_targeted_recovery_forwarding(monkeypatch):
    def request(service,method,path,**kwargs):
        assert (service,method,path)==('camel','POST','/integrations/attendance/run')
        assert kwargs['headers']=={'X-Lab-Recovery-Id':'20'}
        return httpx.Response(200,json={'status':'COMPLETED','processed':1})
    monkeypatch.setattr(m,'request',request)
    c=TestClient(m.app)
    assert c.post('/ui/camel/attendance/run?recovery_id=20',headers={'X-Lab-Request':'console'}).json()['body']['processed']==1
    assert c.post('/ui/camel/attendance/run?recovery_id=-1',headers={'X-Lab-Request':'console'}).status_code==422


def test_run_log_filter(tmp_path,monkeypatch):
    monkeypatch.setattr(m,'EVIDENCE',tmp_path)
    p=tmp_path/'events';p.mkdir()
    for index in range(4):
        (p/f'{index}.json').write_text(json.dumps({'run_id':'a' if index==0 else 'b','status':'RETRYING','http_status':503}))
    r=TestClient(m.app).get('/ui/logs?limit=1&run_id=a').json()['events']
    assert len(r)==1 and r[0]['run_id']=='a'


def test_batch_limit_shared_config_change(tmp_path,monkeypatch):
    frontend=tmp_path/'frontend'; frontend.mkdir()
    camel=tmp_path/'integrations'/'camel';camel.mkdir(parents=True)
    monkeypatch.setattr(m,'BASE',frontend)
    monkeypatch.setattr(m,'token_headers',lambda _: {})
    paths=[]
    def request(service,method,path,**kwargs):
        paths.append(path)
        return httpx.Response(200,text='attendance_id,source_version\n20,2\n',headers={'Content-Type':'text/csv','X-Total-Count':'1200','X-Pending-Count':'1'})
    monkeypatch.setattr(m,'request',request)
    client=TestClient(m.app)
    for limit in (50,100):
        (camel/'application.properties').write_text(f'batch.limit={limit}\n')
        assert client.get('/ui/attendance').status_code==200
    assert paths==['/attendance/pending.csv?limit=50','/attendance/pending.csv?limit=100']

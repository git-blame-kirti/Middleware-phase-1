"""Actual downstream HTTP responses and persistence with preconfigured incidents."""
from fastapi.testclient import TestClient
from destination.fault_target import FaultInjectionMiddleware, target_app, incident_plan


def client(tmp_path, monkeypatch, rules):
    monkeypatch.setenv('LAB_TARGET_DB', str(tmp_path / 'seeded.sqlite3'))
    monkeypatch.setenv('LAB_TARGET_CLIENT_ID','lab-destination')
    monkeypatch.setenv('LAB_TARGET_CLIENT_SECRET','lab-destination-secret')
    c=TestClient(FaultInjectionMiddleware(target_app,rules=rules))
    t=c.post('/oauth/token',data={'grant_type':'client_credentials','client_id':'lab-destination','client_secret':'lab-destination-secret'})
    assert t.status_code==200
    c.headers.update({'Authorization':'Bearer '+t.json()['access_token']})
    return c


def attendance(i):
    return {'attendance_id':str(i),'employee_id':'1','email':'test@example.com','work_date':'2026-11-29','login_time':'09:00:00','logout_time':'17:00:00','hours_worked':'8.00','source_version':'1'}


def test_seed_plan_uses_actual_order_and_leaves_normal_first():
    rules=incident_plan([51,73,80,91,102],[14,19,20,22,24])
    assert [(r['record_id'],r['status'],r['count']) for r in rules if r['kind']=='attendance']==[(73,503,2),(80,401,1),(91,422,1),(102,503,3)]
    assert len(rules)==8
    assert incident_plan([], [14])==[]


def test_mixed_batch_and_recovery(tmp_path,monkeypatch):
    c=client(tmp_path,monkeypatch,incident_plan([51,52,53,54,55],[]))
    post=lambda i: c.post('/registry/attendance',json=attendance(i))
    assert post(51).status_code==201
    assert [post(52).status_code for _ in range(3)]==[503,503,201]
    assert post(53).status_code==401
    assert post(53).status_code==201
    assert post(54).status_code==422
    assert c.get('/registry/attendance/54').status_code==404
    assert [post(55).status_code for _ in range(3)]==[503,503,503]
    assert c.get('/registry/attendance/55').status_code==404
    assert post(55).status_code==201
    assert post(54).status_code==201
    assert post(55).json()['result']=='ALREADY_APPLIED'
    assert c.get('/registry/attendance').json()['total']==5


def test_employee_incident_and_duplicate(tmp_path,monkeypatch):
    c=client(tmp_path,monkeypatch,incident_plan([], [11,14,15,16,17]))
    xml='<EmployeeRecord><EmployeeId>14</EmployeeId><FullName>Test Employee</FullName><Email>test@example.com</Email><Department>Engineering</Department><Designation>Analyst</Designation><Status>ACTIVE</Status></EmployeeRecord>'
    post=lambda: c.post('/registry/employees',content=xml,headers={'Content-Type':'application/xml'})
    assert [post().status_code for _ in range(3)]==[503,503,201]
    assert post().json()['result']=='ALREADY_APPLIED'


def test_unauthorized_does_not_consume_incident(tmp_path,monkeypatch):
    c=client(tmp_path,monkeypatch,incident_plan([1,2],[]))
    assert c.post('/registry/attendance',json=attendance(2),headers={'Authorization':'Bearer invalid'}).status_code==401
    assert [c.post('/registry/attendance',json=attendance(2)).status_code for _ in range(3)]==[503,503,201]


def test_no_runtime_control_or_read_side_effect(tmp_path,monkeypatch):
    c=client(tmp_path,monkeypatch,incident_plan([1,2],[]))
    assert c.post('/_lab/fault',json={'count':0}).status_code==404
    assert c.get('/registry/attendance/2').status_code==404
    assert c.get('/health').status_code==200
    assert [c.post('/registry/attendance',json=attendance(2)).status_code for _ in range(3)]==[503,503,201]


def test_real_invalid_data_rejected_by_underlying_destination(tmp_path,monkeypatch):
    c=client(tmp_path,monkeypatch,[])
    payload=attendance(9);payload['hours_worked']='25.00'
    assert c.post('/registry/attendance',json=payload).status_code==422
    assert c.get('/registry/attendance/9').status_code==404

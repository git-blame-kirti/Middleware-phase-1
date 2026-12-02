import importlib.util
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
spec=importlib.util.spec_from_file_location('lab_target', Path(__file__).resolve().parents[1]/'target_api.py')
module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
XML='<EmployeeRecord><EmployeeId>11</EmployeeId><FullName>A &amp; B</FullName><Email>a@mock.example</Email><Department>Research &amp; Development</Department><Designation>Engineer</Designation><Status>ACTIVE</Status></EmployeeRecord>'
@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setenv('LAB_TARGET_DB',str(tmp_path/'target.sqlite3'))
    return TestClient(module.app)
def headers(client):
    t=client.post('/oauth/token',data={'grant_type':'client_credentials','client_id':'lab-destination','client_secret':'lab-destination-secret'})
    assert t.status_code==200
    return {'Authorization':'Bearer '+t.json()['access_token'],'Content-Type':'application/xml'}
def test_auth(client):
    assert client.get('/health').status_code==200
    assert client.get('/registry/employees').status_code==401
    assert client.post('/registry/employees',content=XML,headers={'Authorization':'Bearer fake','Content-Type':'application/xml'}).status_code==401
    assert client.post('/oauth/token',data={'grant_type':'client_credentials','client_id':'bad','client_secret':'bad'}).status_code==401
def test_persistence_and_replay(client):
    h=headers(client)
    assert client.post('/registry/employees',content=XML,headers=h).status_code==201
    assert client.get('/registry/employees/11',headers=h).json()['Department']=='Research & Development'
    assert client.post('/registry/employees',content=XML,headers=h).json()['result']=='ALREADY_APPLIED'
    assert client.post('/registry/employees',content=XML.replace('Engineer','Manager'),headers=h).status_code==409
    assert client.get('/registry/employees',headers=h).json()=={'total':1,'employee_ids':[11]}
    assert TestClient(module.app).get('/registry/employees/11',headers=h).status_code==200
def test_invalid_contract(client):
    h=headers(client)
    for bad in [XML.replace('&amp;','&'),XML.replace('<Email>a@mock.example</Email>',''),XML.replace('ACTIVE','INVALID'), '<!DOCTYPE x>'+XML]:
        assert client.post('/registry/employees',content=bad,headers=h).status_code==400
    assert client.get('/registry/employees',headers=h).json()['total']==0

def test_attendance_persistence(client):
    h=headers(client); h.pop('Content-Type')
    row={'attendance_id':20,'employee_id':1,'email':'a@mock.example','work_date':'2026-10-27','login_time':'09:18:00','logout_time':'18:50:00','hours_worked':'9.53'}
    assert client.post('/registry/attendance',json=row,headers=h).status_code==201
    assert client.get('/registry/attendance/20',headers=h).json()==row
    assert client.post('/registry/attendance',json={**row,'hours_worked':9.53},headers=h).status_code==200
    assert client.post('/registry/attendance',json={**row,'email':'b@mock.example'},headers=h).status_code==409
    assert client.get('/registry/attendance',headers=h).json()=={'total':1}
    assert TestClient(module.app).get('/registry/attendance/20',headers=h).status_code==200

def test_attendance_validation(client):
    h=headers(client); h.pop('Content-Type')
    row={'attendance_id':20,'employee_id':1,'email':'a@mock.example','work_date':'2026-10-27','login_time':'09:18:00','logout_time':'18:50:00','hours_worked':'9.53'}
    assert client.post('/registry/attendance',json=row).status_code==401
    for patch in [{'email':'bad'},{'hours_worked':'5.00'},{'logout_time':'08:00:00'},{'attendance_id':0}]:
        assert client.post('/registry/attendance',json={**row,**patch},headers=h).status_code==422
    assert client.get('/registry/attendance',headers=h).json()=={'total':0}

def test_versioned_attendance(client):
    h=headers(client); h.pop('Content-Type')
    row={'attendance_id':20,'employee_id':1,'email':'a@mock.example','work_date':'2026-10-27','login_time':'09:18:00','logout_time':'18:50:00','hours_worked':'9.53'}
    assert client.post('/registry/attendance',json=row,headers=h).status_code==201
    # Existing legacy data can be adopted without rewriting the business record.
    r=client.post('/registry/attendance',json={**row,'source_version':1},headers=h)
    assert r.status_code==200 and r.json()=={'attendance_id':20,'result':'ALREADY_APPLIED','source_version':1}
    changed={**row,'email':'b@mock.example','source_version':2}
    r=client.post('/registry/attendance',json=changed,headers=h)
    assert r.status_code==200 and r.json()['result']=='UPDATED'
    assert client.get('/registry/attendance/20',headers=h).json()['email']=='b@mock.example'
    assert client.post('/registry/attendance',json=changed,headers=h).json()['result']=='ALREADY_APPLIED'
    assert client.post('/registry/attendance',json={**row,'source_version':1},headers=h).status_code==409
    assert client.post('/registry/attendance',json={**row,'source_version':2},headers=h).status_code==409
    assert client.get('/registry/attendance',headers=h).json()=={'total':1}

def test_legacy_conflict_not_overwritten(client):
    h=headers(client); h.pop('Content-Type')
    row={'attendance_id':20,'employee_id':1,'email':'a@mock.example','work_date':'2026-10-27','login_time':'09:18:00','logout_time':'18:50:00','hours_worked':'9.53'}
    assert client.post('/registry/attendance',json=row,headers=h).status_code==201
    assert client.post('/registry/attendance',json={**row,'email':'different@mock.example','source_version':1},headers=h).status_code==409
    assert client.get('/registry/attendance/20',headers=h).json()==row

V2_XML=XML.replace('</EmployeeRecord>', '<EmployeeCode>EMP-11</EmployeeCode></EmployeeRecord>')

def test_v2_new_record_and_replay(client):
    h=headers(client)
    assert client.post('/registry/employees',content=V2_XML,headers=h).status_code==201
    assert client.get('/registry/employees/11',headers=h).json()['EmployeeCode']=='EMP-11'
    assert client.post('/registry/employees',content=V2_XML,headers=h).json()['result']=='ALREADY_APPLIED'
    assert client.get('/registry/employees',headers=h).json()['total']==1

def test_v1_upgrade_then_legacy_rollback_replay(client):
    h=headers(client)
    assert client.post('/registry/employees',content=XML,headers=h).status_code==201
    before=client.get('/registry/employees/11',headers=h).json()
    r=client.post('/registry/employees',content=V2_XML,headers=h)
    assert r.status_code==200 and r.json()['result']=='UPDATED'
    after=client.get('/registry/employees/11',headers=h).json()
    assert after=={**before,'EmployeeCode':'EMP-11'}
    assert client.post('/registry/employees',content=XML,headers=h).json()['result']=='ALREADY_APPLIED'
    assert client.get('/registry/employees/11',headers=h).json()==after
    assert client.post('/registry/employees',content=V2_XML,headers=h).json()['result']=='ALREADY_APPLIED'
    assert client.get('/registry/employees',headers=h).json()['total']==1

def test_v2_invalid_code_and_duplicate_field(client):
    h=headers(client)
    for bad in [V2_XML.replace('EMP-11','EMP-12'),V2_XML.replace('EMP-11','11'),V2_XML.replace('EMP-11',''),V2_XML.replace('</EmployeeRecord>','<EmployeeCode>EMP-11</EmployeeCode></EmployeeRecord>')]:
        assert client.post('/registry/employees',content=bad,headers=h).status_code==400
    assert client.get('/registry/employees',headers=h).json()['total']==0

def test_v2_upgrade_never_overwrites_existing_business_data(client):
    h=headers(client)
    assert client.post('/registry/employees',content=XML,headers=h).status_code==201
    before=client.get('/registry/employees/11',headers=h).json()
    assert client.post('/registry/employees',content=V2_XML.replace('Engineer','Manager'),headers=h).status_code==409
    assert client.get('/registry/employees/11',headers=h).json()==before
    assert client.post('/registry/employees',content=V2_XML,headers=h).status_code==200
    assert client.post('/registry/employees',content=XML.replace('Engineer','Manager'),headers=h).status_code==409
    assert client.get('/registry/employees/11',headers=h).json()=={**before,'EmployeeCode':'EMP-11'}

def test_v1_v2_xsd_contracts():
    etree=pytest.importorskip('lxml.etree')
    root=Path(__file__).resolve().parents[2]
    v1=etree.XMLSchema(etree.parse(str(root/'change_management/v1/employee.xsd')))
    v2=etree.XMLSchema(etree.parse(str(root/'integrations/camel/employee.xsd')))
    assert v1.validate(etree.fromstring(XML.encode()))
    assert not v1.validate(etree.fromstring(V2_XML.encode()))
    assert v2.validate(etree.fromstring(V2_XML.encode()))
    assert not v2.validate(etree.fromstring(XML.encode()))
    assert not v2.validate(etree.fromstring(V2_XML.replace('EMP-11','11').encode()))

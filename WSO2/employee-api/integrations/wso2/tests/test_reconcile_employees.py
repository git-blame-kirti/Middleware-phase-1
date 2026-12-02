import random
import httpx
import pytest
from faker import Faker
from sqlalchemy import create_engine, text
from integrations.wso2.reconcile_employees import reconcile
from seed import make_employees

@pytest.fixture
def engine():
    engine=create_engine('sqlite://')
    with engine.begin() as c:
        c.execute(text('CREATE TABLE departments(id INTEGER PRIMARY KEY,name TEXT)'))
        c.execute(text('CREATE TABLE employees(id INTEGER PRIMARY KEY,full_name TEXT,email TEXT,department_id INT,designation TEXT,status TEXT,sync_status TEXT,updated_at TEXT)'))
        c.execute(text("INSERT INTO departments VALUES(1,'Engineering')"))
        for i,state in enumerate(['SYNCED','SYNCED','SYNCED','PENDING','FAILED'],1):
            c.execute(text("INSERT INTO employees VALUES(:id,'Name','a@example.com',1,'Engineer','ACTIVE',:state,NULL)"),{'id':i,'state':state})
    return engine

def statuses(engine):
    with engine.connect() as c: return dict(c.execute(text('SELECT id,sync_status FROM employees')).all())

def readback(i):
    if i==2: return httpx.Response(404,request=httpx.Request('GET','http://target'))
    return httpx.Response(200,json={'EmployeeId':str(i),'FullName':'Wrong' if i==3 else 'Name','Email':'a@example.com','Department':'Engineering','Designation':'Engineer','Status':'ACTIVE','EmployeeCode':f'EMP-{i}'},request=httpx.Request('GET','http://target'))

def test_preview_no_mutation(engine):
    report=reconcile(engine,readback)
    assert report['missing_destination']==[2] and report['mismatched_destination']==[3]
    assert statuses(engine)=={1:'SYNCED',2:'SYNCED',3:'SYNCED',4:'PENDING',5:'FAILED'}

def test_apply_and_repeat(engine):
    report=reconcile(engine,readback,True)
    assert report['retained_synced']==[1] and report['changed_to_pending']==[2,3]
    assert statuses(engine)=={1:'SYNCED',2:'PENDING',3:'PENDING',4:'PENDING',5:'FAILED'}
    assert reconcile(engine,readback,True)['changed_to_pending']==[]

def test_failure_no_partial_writes(engine):
    def broken(i):
        if i==3: return httpx.Response(503,request=httpx.Request('GET','http://target'))
        return readback(i)
    with pytest.raises(httpx.HTTPStatusError): reconcile(engine,broken,True)
    assert statuses(engine)[2]=='SYNCED'

def test_invalid_payload_no_writes(engine):
    with pytest.raises(RuntimeError): reconcile(engine,lambda i:httpx.Response(200,json={},request=httpx.Request('GET','http://target')),True)
    assert statuses(engine)[1]=='SYNCED'

def test_seed_wso2_all_pending_camel_unchanged():
    def rows(flag): return make_employees(15,Faker('en_IN'),random.Random(42),all_pending=flag)
    assert all(x['sync_status']=='PENDING' for x in rows(True))
    assert sum(x['sync_status']=='SYNCED' for x in rows(False))==10

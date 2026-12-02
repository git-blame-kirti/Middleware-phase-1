import importlib.util
import json
import shutil
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('cm',Path(__file__).resolve().parents[1]/'manage.py')
cm=importlib.util.module_from_spec(spec); spec.loader.exec_module(cm)

@pytest.fixture
def lab(tmp_path,monkeypatch):
    camel=tmp_path/'integrations'/'camel'; camel.mkdir(parents=True)
    for name in cm.FILES:
        shutil.copyfile(cm.PROFILES/'v2'/name,camel/name)
    monkeypatch.setattr(cm,'ROOT',tmp_path)
    monkeypatch.setattr(cm,'CAMEL',camel)
    monkeypatch.setattr(cm,'EVIDENCE',camel/'evidence')
    monkeypatch.setattr(cm,'OUTPUT',tmp_path/'change_management'/'evidence')
    monkeypatch.setattr(cm,'port_active',lambda:False)
    return camel


def seed(run,version,limit,readback_code=None,employee_id=14):
    # Synthetic test-only fixture, never written to the user's runtime evidence.
    p=cm.EVIDENCE/'payloads'; p.mkdir(parents=True,exist_ok=True)
    e=cm.EVIDENCE/'events'; e.mkdir(exist_ok=True)
    src=dict(id=employee_id,full_name='Test & Employee',email='test@example.test',department_name='R&D',designation='Engineer',status='ACTIVE')
    dst=dict(zip(cm.FIELDS,[employee_id,src['full_name'],src['email'],src['department_name'],src['designation'],src['status']]))
    import xml.etree.ElementTree as ET
    root=ET.Element('EmployeeRecord')
    for k,v in dst.items(): ET.SubElement(root,k).text=str(v)
    if version=='v2': ET.SubElement(root,'EmployeeCode').text=f'EMP-{employee_id}'
    if readback_code is not None: dst['EmployeeCode']=readback_code
    (p/f'employee-{run}-source.json').write_text(json.dumps({'data':src}))
    (p/f'employee-{run}-outbound.xml').write_text(ET.tostring(root,encoding='unicode'))
    (p/f'employee-{run}-readback.json').write_text(json.dumps(dst))
    (e/f'{run}.json').write_text(json.dumps(dict(kind='EMPLOYEE',stage='SOURCE_ACK',status='SUCCESS',run_id=run)))
    (p/f'batch-{run}-source.csv').write_text('attendance_id\n')
    (cm.EVIDENCE/f'attendance-{run}.json').write_text(json.dumps({'summary':dict(trigger='MANUAL',run_id=run,extracted=limit,pending_at_extraction=1200,status='PARTIAL',created=3,updated=0,already_applied=0,rejected=1,conflicts=0,failed=1,deferred=limit-5)}))


def test_version_cycle_and_evidence(lab):
    p=lab/'application.properties'; p.write_bytes(p.read_bytes()+b'\ncustom.setting=preserved\n')
    cm.apply('baseline'); assert b'batch.limit=50' in p.read_bytes()
    seed('baseline1','v1',50); assert cm.capture()['employee']['employee_id']==14
    cm.apply('updated'); assert b'batch.limit=150' in p.read_bytes()
    seed('updated1','v2',150,'EMP-14'); assert cm.capture()['batch']['full_limit_demonstrated']
    cm.apply('rollback'); seed('rollback1','v1',50,'EMP-14'); cm.capture()
    report=cm.report().read_text(); assert 'baseline1' in report and 'updated1' in report and 'rollback1' in report and 'EMP-14' in report and '&lt;EmployeeCode&gt;' in report
    assert b'custom.setting=preserved' in p.read_bytes()
    assert len(list((cm.OUTPUT/'backups').iterdir()))==3


def test_blocks_live_and_custom_files(lab,monkeypatch):
    monkeypatch.setattr(cm,'port_active',lambda:True)
    with pytest.raises(RuntimeError): cm.apply('baseline')
    monkeypatch.setattr(cm,'port_active',lambda:False)
    (lab/'employee.xml.ftl').write_text('custom')
    with pytest.raises(ValueError,match='differs'): cm.apply('baseline')
    assert (lab/'employee.xml.ftl').read_text()=='custom'


def test_rejects_missing_old_or_wrong_employee(lab):
    cm.apply('baseline')
    with pytest.raises(ValueError): cm.capture()
    seed('old','v1',50,'EMP-14')
    with pytest.raises(ValueError): cm.capture()
    seed('valid','v1',50); cm.capture(); cm.apply('updated')
    seed('different','v2',100,'EMP-15',15)
    with pytest.raises(ValueError): cm.capture()


def test_batch_limit_preserves_properties():
    assert cm.change_limit(b'a=1\r\nbatch.limit=50\r\nb=2\r\n',100)==b'a=1\r\nbatch.limit=100\r\nb=2\r\n'
    with pytest.raises(ValueError): cm.change_limit(b'batch.limit=50\nbatch.limit=100',50)

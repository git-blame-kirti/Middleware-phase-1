import json
from integrations.wso2 import notifier as n
def test_outbox_is_durable_and_receipt_suppresses_duplicates(tmp_path,monkeypatch):
 monkeypatch.setattr(n,'ROOT',tmp_path);(tmp_path/'outbox').mkdir()
 item={'run_id':'abc','subject':'Failure','report':{'status':'FAILED'}};(tmp_path/'outbox/abc.json').write_text(json.dumps(item))
 class SMTP:
  sends=0
  def __init__(self,*a,**kw):pass
  def __enter__(self):return self
  def __exit__(self,*a):pass
  def send_message(self,msg):SMTP.sends+=1;assert msg['To']=='middleware-team@example.test'
 monkeypatch.setattr(n.smtplib,'SMTP',SMTP)
 n.dispatch_once();n.dispatch_once()
 assert SMTP.sends==1
 assert (tmp_path/'outbox/abc.json').exists()
 assert json.loads((tmp_path/'notifications/abc.json').read_text())['status']=='SENT'
def test_smtp_failure_remains_queued(tmp_path,monkeypatch):
 monkeypatch.setattr(n,'ROOT',tmp_path);(tmp_path/'outbox').mkdir()
 (tmp_path/'outbox/a.json').write_text(json.dumps({'run_id':'a','subject':'Failure','report':{}}))
 def broken(*a,**kw):raise OSError('unavailable')
 monkeypatch.setattr(n.smtplib,'SMTP',broken);n.dispatch_once()
 assert not (tmp_path/'notifications/a.json').exists()
 assert (tmp_path/'outbox/a.json').exists()

def test_failed_report_reconciled_after_enqueue_crash(tmp_path,monkeypatch):
 monkeypatch.setattr(n,'ROOT',tmp_path);(tmp_path/'runs').mkdir()
 (tmp_path/'runs/a.json').write_text(json.dumps({'run_id':'a','status':'FAILED','kind':'employee'}))
 def broken(*a,**kw):raise OSError('offline')
 monkeypatch.setattr(n.smtplib,'SMTP',broken);n.dispatch_once()
 assert json.loads((tmp_path/'outbox/a.json').read_text())['report']['status']=='FAILED'

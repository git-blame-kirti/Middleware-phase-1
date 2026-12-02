"""Durable local notification outbox -> Mailpit SMTP sink; never a real recipient."""
import json,os,smtplib,time,logging
from pathlib import Path
from email.message import EmailMessage
ROOT=Path(os.getenv('WSO2_EVIDENCE_DIR',str(Path(__file__).parent/'evidence')))
log=logging.getLogger('wso2.notifier')
def atomic(path,data):
 temp=path.with_suffix('.tmp');temp.write_text(json.dumps(data,indent=2),encoding='utf-8');temp.replace(path)
def dispatch_once():
 (ROOT/'notifications').mkdir(parents=True,exist_ok=True)
 (ROOT/'outbox').mkdir(parents=True,exist_ok=True)
 # Reconcile a crash between writing the failed report and enqueueing its notice.
 for report in (ROOT/'runs').glob('*.json'):
  if report.is_symlink():continue
  try:
   data=json.loads(report.read_text())
   if data.get('status') in {'FAILED','PARTIAL_FAILURE'} and not (ROOT/'outbox'/report.name).exists():
    atomic(ROOT/'outbox'/report.name,{'run_id':data['run_id'],'status':'QUEUED','created_at':time.time(),'subject':'WSO2 integration requires attention','report':data})
  except (ValueError,OSError,KeyError):continue
 for path in (ROOT/'outbox').glob('*.json'):
  if path.is_symlink():continue
  try:
   data=json.loads(path.read_text());receipt=ROOT/'notifications'/path.name
   if receipt.exists() and json.loads(receipt.read_text()).get('status')=='SENT':continue
   msg=EmailMessage();msg['From']='wso2-monitor@example.test';msg['To']='middleware-team@example.test';msg['Subject']=data['subject']
   msg['Message-ID']=f"<{data['run_id']}@wso2.local.test>";msg.set_content(json.dumps(data['report'],indent=2))
   with smtplib.SMTP(os.getenv('WSO2_SMTP_HOST','127.0.0.1'),int(os.getenv('WSO2_SMTP_PORT','1025')),timeout=5) as smtp:smtp.send_message(msg)
   atomic(receipt,{'run_id':data['run_id'],'status':'SENT','destination':'Local Mailpit capture','sent_at':time.time()})
  except Exception as exc:
   log.warning('Notification remains queued: %s',type(exc).__name__)
if __name__=='__main__':
 logging.basicConfig(level=logging.INFO)
 while True:dispatch_once();time.sleep(5)

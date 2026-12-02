"""Generate reviewable Synapse artifacts; no build-system or Maven dependency."""
from pathlib import Path
from xml.sax.saxutils import escape
import shutil
from xml.dom import minidom
ROOT=Path(__file__).resolve().parent
BASE=ROOT/'synapse-configs/default'
NS='http://ws.apache.org/ns/synapse'
def p(k,v):return f'<property name="{k}" value="{escape(str(v))}"/>'
def script(fn):return f'<script language="js" key="wso2-flow-js" function="{fn}"/>'
def op(action):return f'<class name="lab.wso2.Operations"><property name="action" value="{action}"/></class>'
def seq(name):return f'<sequence key="{name}"/>'
def filt(test,yes,no=''):return f'<filter xpath="{escape(test, {chr(34): "&quot;"})}"><then>{yes}</then><else>{no}</else></filter>'
def ok(yes,no=''):return filt("$ctx:record.ok = 'true'",yes,no)
def write(folder,name,text):
 path=BASE/folder/(name+'.xml');path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text,encoding='utf-8')
def sequence(name,content,fault=True):
 content=content.replace('<respond/>','<property name="NO_ENTITY_BODY" scope="axis2" action="remove"/><property name="messageType" value="application/json" scope="axis2"/><property name="TRANSPORT_HEADERS" scope="axis2" action="remove"/><respond/>')
 write('sequences',name,f'<sequence xmlns="{NS}" name="{name}"'+(' onError="wso2-fault"' if fault else '')+'>'+content+'</sequence>')
def reply(body,status=200):return f'<payloadFactory media-type="json"><format>{body}</format><args/></payloadFactory><property name="HTTP_SC" value="{status}" scope="axis2"/><respond/>'
auth=op('authorize')+filt("$ctx:authorized != 'true'",reply('{"detail":"Invalid console control key"}',401))
http='<class name="lab.wso2.HttpExchange"/>'
finish=op('finish')+script('respondRun')+'<property name="messageType" value="application/json" scope="axis2"/>'
write('local-entries','wso2-flow-js',f'<localEntry xmlns="{NS}" key="wso2-flow-js"><![CDATA[{(ROOT/"resources/flow.js").read_text()}]]></localEntry>')
for version in ('v1','v2'):
 xsd=(ROOT.parent.parent/'change_management'/version/'employee.xsd').read_text().split('?>',1)[-1]
 write('local-entries','wso2-employee-'+version,f'<localEntry xmlns="{NS}" key="wso2-employee-{version}">{xsd}</localEntry>')
 fields=[('EmployeeId','id'),('FullName','full_name'),('Email','email'),('Department','department_name'),('Designation','designation'),('Status','status')]
 xml='<EmployeeRecord xmlns="">'+''.join(f'<{tag}>${i+1}</{tag}>' for i,(tag,k) in enumerate(fields))
 if version=='v2':xml+='<EmployeeCode>EMP-$1</EmployeeCode>'
 xml+='</EmployeeRecord>'
 args=''.join(f'<arg evaluator="json" expression="$.{k}"/>' for _,k in fields)
 transform=f'<payloadFactory media-type="xml"><format>{xml}</format><args>{args}</args></payloadFactory>'
 validate=f'<validate cache-schema="false"><schema key="wso2-employee-{version}"/><on-fail>{script("validationFailed")}</on-fail></validate>'
 content=p('contract.version',version)+p('batch.limit',50 if version=='v1' else 150)+filt("not($ctx:contract.inspect = 'true')",transform+validate)
 (ROOT/'versions'/f'employee-contract-{version}.xml').write_text(f'<sequence xmlns="{NS}" name="wso2-employee-contract" onError="wso2-fault">{content}</sequence>')
# Do not overwrite a deliberately deployed v2 when regenerating.
active=BASE/'sequences/wso2-employee-contract.xml'
if not active.exists():shutil.copyfile(ROOT/'versions/employee-contract-v1.xml',active)
sequence('wso2-fault',script('fatal')+finish+filt("$ctx:run.trigger != 'SCHEDULED'",'<property name="HTTP_SC" value="500" scope="axis2"/><respond/>','<drop/>'),False)
flow=script('employeeRead')+http+script('employeeSource')
flow+=ok(op('capture')+seq('wso2-employee-contract')+ok(script('employeeXml')+op('capture')+http+script('employeeDelivered')+ok(http+script('employeeReadback')+ok(op('capture')+http+script('employeeAck')))))
# Preserve the failure record; a failure flag does not mask delivery errors.
flow+=filt("$ctx:record.ok != 'true'",script('employeeFailureAck')+http)
flow+=op('record')+script('employeeReport')+finish
flow+=filt("$ctx:record.ok != 'true'",'<property name="HTTP_SC" value="502" scope="axis2"/>','<property name="HTTP_SC" value="200" scope="axis2"/>')+'<respond/>'
sequence('wso2-employee',flow)
row=script('nextRow')+ok(op('capture')+http+script('rowDelivered')+ok(http+script('rowReadback')+ok(op('capture'))))
row+=filt("$ctx:row.ackable = 'true'",script('rowAcknowledge')+http+script('rowAck'))+op('record')+script('collectRow')
sequence('wso2-batch-row-loop',filt('number($ctx:batch.index) < number($ctx:batch.chunk.end)',row+seq('wso2-batch-row-loop')))
sequence('wso2-batch-loop',filt('number($ctx:batch.index) < number($ctx:batch.count)',script('chunkStart')+seq('wso2-batch-row-loop')+seq('wso2-batch-loop')))
inspect=p('contract.inspect','true')+seq('wso2-employee-contract')
batch=op('start')+filt("$ctx:run.accepted = 'true'",inspect+script('batchExtract')+http+script('batchParse')+filt("$ctx:batch.valid = 'true'",op('capture')+seq('wso2-batch-loop')+script('batchReport'))+finish+filt("$ctx:run.trigger = 'SCHEDULED'",'<drop/>','<respond/>'),filt("$ctx:run.trigger = 'SCHEDULED'",'<drop/>',reply('{"detail":"Runtime busy or maintenance enabled"}',409)))
sequence('wso2-batch',batch)
sequence('wso2-scheduled',p('run.trigger','SCHEDULED')+script('initBatch')+seq('wso2-batch'))
write('tasks','wso2-attendance-schedule',f'''<task xmlns="{NS}" name="wso2-attendance-schedule" class="org.apache.synapse.startup.tasks.MessageInjector" group="synapse.simple.quartz">
<trigger interval="300"/><property xmlns:t="http://www.wso2.org/products/wso2commons/tasks" name="injectTo" value="sequence"/>
<property xmlns:t="http://www.wso2.org/products/wso2commons/tasks" name="sequenceName" value="wso2-scheduled"/>
<property xmlns:t="http://www.wso2.org/products/wso2commons/tasks" name="message"><tick xmlns=""/></property></task>''')
resources=[]
def resource(method,path,content):content=content.replace('<respond/>','<property name="NO_ENTITY_BODY" scope="axis2" action="remove"/><property name="messageType" value="application/json" scope="axis2"/><property name="TRANSPORT_HEADERS" scope="axis2" action="remove"/><respond/>');resources.append(f'<resource methods="{method}" uri-template="{path}"><inSequence>{content}</inSequence><faultSequence>{seq("wso2-fault")}</faultSequence></resource>')
resource('GET','/health',reply('{"status":"UP","runtime":"WSO2 MI","version":"4.5.0"}'))
resource('GET','/version',auth+p('contract.inspect','true')+seq('wso2-employee-contract')+'<script language="js"><![CDATA[mc.setPayloadJSON({contract:String(mc.getProperty("contract.version")),batch_limit:Number(String(mc.getProperty("batch.limit"))),runtime:"4.5.0"});]]></script><respond/>')
resource('POST','/employees/{id}/sync',auth+script('initEmployee')+filt("$ctx:input.valid != 'true'",reply('{"detail":"Invalid employee ID"}',400))+op('start')+filt("$ctx:run.accepted = 'true'",seq('wso2-employee'),reply('{"detail":"Runtime busy or maintenance enabled"}',409)))
resource('POST','/attendance/run',auth+'<property name="recovery.id" expression="$trp:X-Recovery-Id"/>'+script('initBatch')+filt("$ctx:input.valid != 'true'",reply('{"detail":"Invalid recovery ID"}',400))+seq('wso2-batch'))
resource('GET','/control',auth+p('control.command','')+inspect+op('control')+script('control')+'<respond/>')
resource('POST','/control',auth+'<property name="control.command" expression="json-eval($.command)"/>'+filt("$ctx:control.command = 'enable' or $ctx:control.command = 'disable' or $ctx:control.command = 'drain' or $ctx:control.command = 'resume'",inspect+op('control')+script('control')+'<respond/>',reply('{"detail":"Unknown control command"}',400)))
write('api','wso2-evaluation',f'<api xmlns="{NS}" name="wso2-evaluation" context="/wso2">'+''.join(resources)+'</api>')
for folder in [BASE,ROOT/'versions']:
 for path in folder.rglob('*.xml'):
  parsed=minidom.parseString(path.read_text())
  def strip(node):
   for child in list(node.childNodes):
    if child.nodeType==child.TEXT_NODE and not child.data.strip():node.removeChild(child)
    elif child.hasChildNodes():strip(child)
  strip(parsed)
  path.write_text(parsed.toprettyxml(indent='  '),encoding='utf-8')
print('Generated Synapse API, sequences, task and local entries')

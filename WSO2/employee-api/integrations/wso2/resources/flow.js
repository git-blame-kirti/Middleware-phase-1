/* WSO2 Script mediator library. No network or filesystem access. */
function prop(mc,k){var v=mc.getProperty(k);return v===null?"":String(v);}
function put(mc,k,v){mc.setProperty(k,String(v));}
function json(mc,k){return JSON.parse(prop(mc,k));}
function request(mc,service,method,path,body,type,stage){
 put(mc,"http.service",service);put(mc,"http.method",method);put(mc,"http.path",path);
 put(mc,"http.body",body===null?"":typeof body==="string"?body:JSON.stringify(body));
 put(mc,"http.type",type||"application/json");put(mc,"stage",stage);
}
function good(mc){var n=Number(prop(mc,"http.status"));return n>=200&&n<300;}
function result(mc,status,message){return {record_id:prop(mc,"record.id"),status:status,stage:prop(mc,"stage"),http_status:Number(prop(mc,"http.status"))||0,message:message};}
function fail(mc,message){put(mc,"record.result",JSON.stringify(result(mc,"FAILED",message)));put(mc,"record.ok","false");}
function initEmployee(mc){
 var id=prop(mc,"uri.var.id");put(mc,"record.id",id);put(mc,"run.kind","employee");put(mc,"run.trigger","MANUAL");
 put(mc,"input.valid",/^[1-9][0-9]{0,9}$/.test(id)?"true":"false");
}
function employeeRead(mc){request(mc,"source","GET","/employees/"+prop(mc,"record.id"),null,"","SOURCE_GET");}
function employeeSource(mc){
 if(!good(mc)){fail(mc,"Source read failed");return;}
 try{var d=json(mc,"http.response").data;
 if(!d||String(d.id)!==prop(mc,"record.id")||["ACTIVE","INACTIVE","ON_LEAVE"].indexOf(d.status)<0)throw Error("contract");
 ["full_name","email","department_name","designation"].forEach(function(k){if(typeof d[k]!=="string"||!d[k].trim())throw Error(k);});
 put(mc,"employee.source",JSON.stringify(d));put(mc,"capture.name","source.json");put(mc,"capture.body",prop(mc,"http.response"));
 mc.setPayloadJSON(d);put(mc,"record.ok","true");
 }catch(e){put(mc,"stage","SOURCE_VALIDATE");put(mc,"http.status",422);fail(mc,"Source employee contract is invalid");}
}
function employeeXml(mc){
 var xml=String(mc.getPayloadXML());put(mc,"employee.xml",xml);put(mc,"capture.name","outbound.xml");put(mc,"capture.body",xml);
 request(mc,"target","POST","/registry/employees",xml,"application/xml","TARGET_POST");
}
function employeeDelivered(mc){
 if(!good(mc)){fail(mc,"Destination rejected delivery");return;}
 try{put(mc,"delivery.result",json(mc,"http.response").result);}catch(e){fail(mc,"Invalid destination acknowledgement");return;}
 request(mc,"target","GET","/registry/employees/"+prop(mc,"record.id"),null,"","TARGET_READBACK");
}
function employeeReadback(mc){
 if(!good(mc)){fail(mc,"Destination readback failed");return;}
 try{var a=json(mc,"employee.source"),b=json(mc,"http.response"),map={EmployeeId:"id",FullName:"full_name",Email:"email",Department:"department_name",Designation:"designation",Status:"status"};
 Object.keys(map).forEach(function(k){if(String(b[k])!==String(a[map[k]]))throw Error(k);});
 if(prop(mc,"contract.version")==="v2"&&b.EmployeeCode!=="EMP-"+a.id)throw Error("EmployeeCode");
 put(mc,"capture.name","readback.json");put(mc,"capture.body",prop(mc,"http.response"));
 request(mc,"source","PATCH","/employees/"+prop(mc,"record.id"),{sync_status:"SYNCED"},"application/json","SOURCE_ACK");
 }catch(e){put(mc,"stage","READBACK_VERIFY");put(mc,"http.status",409);fail(mc,"Delivered employee does not match source contract");}
}
function employeeAck(mc){
 if(!good(mc)){fail(mc,"Delivery verified but source acknowledgement failed; replay is safe");return;}
 var r=result(mc,"SUCCESS","Destination verified and source acknowledged");r.delivery=prop(mc,"delivery.result");r.contract=prop(mc,"contract.version");
 put(mc,"record.result",JSON.stringify(r));
}
function employeeFailureAck(mc){request(mc,"source","PATCH","/employees/"+prop(mc,"record.id"),{sync_status:"FAILED"},"application/json","SOURCE_FAILURE_FLAG");}
function employeeReport(mc){var r=json(mc,"record.result");put(mc,"run.report",JSON.stringify({status:r.status,contract:prop(mc,"contract.version"),results:[r]}));}
function respondRun(mc){mc.setPayloadJSON(json(mc,"run.report"));}
function validationFailed(mc){put(mc,"stage","XSD_VALIDATE");put(mc,"http.status",422);fail(mc,"Outbound XML failed the deployed XSD");}
function fatal(mc){
 put(mc,"http.status",500);put(mc,"stage","RUNTIME_FAULT");
 put(mc,"run.report",JSON.stringify({status:"FAILED",stage:"RUNTIME_FAULT",message:"Runtime fault; inspect WSO2 server logs using the run ID",run_id:prop(mc,"run.id")}));
}
// RFC 4180 parser: escaped quotes, quoted newlines, CRLF, BOM and strict arity.
function parseCsv(text){
 text=text.replace(/^\uFEFF/,"");var rows=[],row=[],field="",quoted=false,closed=false;
 for(var i=0;i<text.length;i++){
  var c=text[i];
  if(quoted){if(c==='"'){if(text[i+1]==='"'){field+='"';i++;}else{quoted=false;closed=true;}}else field+=c;continue;}
  if(c==='"'){if(field||closed)throw Error("Unexpected quote");quoted=true;continue;}
  if(c===','||c==='\n'||c==='\r'){
   row.push(field);field="";closed=false;
   if(c!==','){if(c==='\r'&&text[i+1]==='\n')i++;rows.push(row);row=[];}continue;
  }
  if(closed)throw Error("Characters after quote");field+=c;
 }
 if(quoted)throw Error("Unterminated quote");
 if(field||closed||row.length){row.push(field);rows.push(row);}
 if(!rows.length)throw Error("Missing CSV header");
 var keys=rows.shift(),expected=["attendance_id","employee_id","email","work_date","login_time","logout_time","hours_worked","source_version"];
 if(JSON.stringify(keys)!==JSON.stringify(expected))throw Error("Unexpected CSV header");
 return rows.map(function(r){if(r.length!==keys.length)throw Error("CSV column count mismatch");var o={};keys.forEach(function(k,j){o[k]=r[j];});return o;});
}
function validRow(r){
 ["attendance_id","employee_id","source_version"].forEach(function(k){if(!/^[1-9][0-9]{0,9}$/.test(String(r[k])))throw Error("Invalid "+k);});
 if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(r.email)||r.email.length>254)throw Error("Invalid email");
 if(!/^\d{4}-\d{2}-\d{2}$/.test(r.work_date)||new Date(r.work_date+"T00:00:00Z").toISOString().slice(0,10)!==r.work_date)throw Error("Invalid work date");
 function sec(s){if(!/^([01]\d|2[0-3]):[0-5]\d:[0-5]\d$/.test(s))throw Error("Invalid local time");var a=s.split(":");return Number(a[0])*3600+Number(a[1])*60+Number(a[2]);}
 var elapsed=(sec(r.logout_time)-sec(r.login_time))/3600,h=Number(r.hours_worked);
 if(!/^\d{1,2}(\.\d{1,2})?$/.test(r.hours_worked)||!(elapsed>0)||h<0||h>24||Math.abs(elapsed-h)>0.010001)throw Error("Inconsistent working hours");
 return {attendance_id:Number(r.attendance_id),employee_id:Number(r.employee_id),email:r.email,work_date:r.work_date,login_time:r.login_time,logout_time:r.logout_time,hours_worked:h.toFixed(2),source_version:Number(r.source_version)};
}
function initBatch(mc){
 put(mc,"run.kind","attendance");if(!prop(mc,"run.trigger"))put(mc,"run.trigger","MANUAL");
 var recovery=prop(mc,"recovery.id");put(mc,"input.valid",(!recovery||/^[1-9][0-9]{0,9}$/.test(recovery))?"true":"false");
}
function batchLimit(mc){var n=Number(prop(mc,"batch.limit"));if(!Number.isInteger(n)||n<1||n>1000)throw Error("Invalid deployed batch limit");return n;}
function batchExtract(mc){var limit=prop(mc,"recovery.id")?1:batchLimit(mc);put(mc,"batch.requested",limit);request(mc,"source","GET","/attendance/pending.csv?limit="+limit+(prop(mc,"recovery.id")?"&attendance_id="+prop(mc,"recovery.id"):""),null,"","BATCH_EXTRACT");}
function batchParse(mc){
 put(mc,"batch.valid","false");
 if(!good(mc)){put(mc,"run.report",JSON.stringify({status:"FAILED",stage:"BATCH_EXTRACT",http_status:Number(prop(mc,"http.status")),results:[]}));return;}
 put(mc,"capture.name","source.csv");put(mc,"capture.body",prop(mc,"http.response"));
 try{var rows=parseCsv(prop(mc,"http.response"));if(rows.length>Number(prop(mc,"batch.requested")))throw Error("Source exceeded page limit");
 put(mc,"batch.rows",JSON.stringify(rows));put(mc,"batch.results","[]");put(mc,"batch.index",0);put(mc,"batch.count",rows.length);put(mc,"batch.valid","true");
 }catch(e){put(mc,"run.report",JSON.stringify({status:"FAILED",stage:"CSV_VALIDATE",message:String(e.message),results:[]}));}
}
function chunkStart(mc){put(mc,"batch.chunk.end",Math.min(Number(prop(mc,"batch.count")),Number(prop(mc,"batch.index"))+32));}
function nextRow(mc){
 var i=Number(prop(mc,"batch.index")),r=json(mc,"batch.rows")[i];
 put(mc,"record.id",r.attendance_id);put(mc,"record.ok","false");put(mc,"row.ackable","false");put(mc,"stage","ROW_VALIDATE");put(mc,"http.status",422);
 if(/^[1-9][0-9]{0,9}$/.test(r.attendance_id)&&/^[1-9][0-9]{0,9}$/.test(r.source_version))put(mc,"row.ackable","true");
 put(mc,"row.source",JSON.stringify(r));
 try{var data=validRow(r);put(mc,"row.payload",JSON.stringify(data));put(mc,"record.ok","true");put(mc,"capture.name","row-"+i+"-outbound.json");put(mc,"capture.body",JSON.stringify(data));
 request(mc,"target","POST","/registry/attendance",data,"application/json","TARGET_POST");
 }catch(e){fail(mc,String(e.message));}
}
function rowDelivered(mc){
 if(!good(mc)){fail(mc,"Destination rejected attendance");return;}
 try{var a=json(mc,"http.response"),d=json(mc,"row.payload");
 if(a.attendance_id!==d.attendance_id||a.source_version!==d.source_version||["CREATED","UPDATED","ALREADY_APPLIED"].indexOf(a.result)<0)throw Error("ack");
 put(mc,"delivery.result",a.result);
 request(mc,"target","GET","/registry/attendance/"+prop(mc,"record.id"),null,"","TARGET_READBACK");
 }catch(e){fail(mc,"Invalid destination acknowledgement");}
}
function rowReadback(mc){
 if(!good(mc)){fail(mc,"Attendance readback failed");return;}
 try{var a=json(mc,"row.payload"),b=json(mc,"http.response");
 Object.keys(a).forEach(function(k){if(k==="source_version")return;if(k==="hours_worked"){if(Number(a[k])!==Number(b[k]))throw Error(k);}else if(String(a[k])!==String(b[k]))throw Error(k);});
 put(mc,"capture.name","row-"+prop(mc,"batch.index")+"-readback.json");put(mc,"capture.body",prop(mc,"http.response"));
 }catch(e){put(mc,"stage","READBACK_VERIFY");put(mc,"http.status",409);fail(mc,"Attendance readback differs from source");}
}
function rowAcknowledge(mc){var d=json(mc,"row.source");request(mc,"source","POST","/attendance/"+d.attendance_id+"/sync-result",{source_version:Number(d.source_version),success:prop(mc,"record.ok")==="true"},"application/json",prop(mc,"record.ok")==="true"?"SOURCE_ACK":"SOURCE_FAILURE_FLAG");}
function rowAck(mc){
 if(prop(mc,"record.ok")==="true"){
 if(!good(mc)){fail(mc,"Delivery verified but source acknowledgement failed; replay is safe");return;}
 var a=json(mc,"http.response"),d=json(mc,"row.source");
 if(a.attendance_id!==Number(d.attendance_id)||a.acked_version<Number(d.source_version)){fail(mc,"Source checkpoint was not acknowledged");return;}
 var r=result(mc,"SUCCESS","Verified and acknowledged");r.delivery=prop(mc,"delivery.result");r.source_version=Number(d.source_version);r.newer_change_pending=a.pending;
 put(mc,"record.result",JSON.stringify(r));
 }else if(!good(mc)){
 var r=json(mc,"record.result");r.failure_flag_http_status=Number(prop(mc,"http.status"));put(mc,"record.result",JSON.stringify(r));
 }
}
function collectRow(mc){var rs=json(mc,"batch.results");rs.push(json(mc,"record.result"));put(mc,"batch.results",JSON.stringify(rs));put(mc,"batch.index",Number(prop(mc,"batch.index"))+1);}
function batchReport(mc){
 var rs=json(mc,"batch.results"),s={extracted:rs.length,processed:rs.length,created:0,updated:0,already_applied:0,rejected:0,conflicts:0,failed:0};
 rs.forEach(function(r){if(r.status==="SUCCESS"){s[r.delivery.toLowerCase()]++;}else if(r.http_status===409)s.conflicts++;else if([400,422].indexOf(r.http_status)>=0)s.rejected++;else s.failed++;});
 put(mc,"run.report",JSON.stringify({status:(s.failed+s.rejected+s.conflicts)?"PARTIAL_FAILURE":"SUCCESS",contract:prop(mc,"contract.version"),configured_batch_limit:batchLimit(mc),requested_batch_limit:Number(prop(mc,"batch.requested")),summary:s,results:rs}));
}
function control(mc){mc.setPayloadJSON(json(mc,"control.result"));}

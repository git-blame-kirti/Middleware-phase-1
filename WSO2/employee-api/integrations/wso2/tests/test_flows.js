const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const ctx={};vm.createContext(ctx);vm.runInContext(fs.readFileSync(__dirname+'/../resources/flow.js','utf8'),ctx);
const header='attendance_id,employee_id,email,work_date,login_time,logout_time,hours_worked,source_version';
const row='1,1,a@example.test,2026-11-30,09:00:00,17:00:00,8.00,1';
let count=0;function test(name,fn){fn();count++;console.log('PASS '+name)}
test('CSV CRLF and quoted fields',()=>assert.equal(ctx.parseCsv(header+'\r\n'+row.replace('a@example.test','"a@example.test"')+'\r\n')[0].email,'a@example.test'));
test('CSV escaped quote and newline',()=>assert.equal(ctx.parseCsv(header+'\n'+row.replace('a@example.test','"a,""b\nc@example.test"'))[0].email,'a,"b\nc@example.test'));
test('CSV UTF8 BOM',()=>assert.equal(ctx.parseCsv('\uFEFF'+header+'\n'+row).length,1));
test('CSV no terminal newline',()=>assert.equal(ctx.parseCsv(header+'\n'+row).length,1));
test('CSV empty batch',()=>assert.equal(ctx.parseCsv(header+'\n').length,0));
test('CSV malformed quotes',()=>assert.throws(()=>ctx.parseCsv(header+'\n'+row.replace('a@example.test','"abc'))));
test('CSV malformed columns',()=>assert.throws(()=>ctx.parseCsv(header+'\n'+row+',extra')));
test('CSV altered header',()=>assert.throws(()=>ctx.parseCsv(header.replace('email','Email')+'\n'+row)));
test('CSV closed quote rejects trailing text',()=>assert.throws(()=>ctx.parseCsv(header+'\n'+row.replace('a@example.test','"abc"def'))));
const good=ctx.parseCsv(header+'\n'+row)[0];
test('Validation normalizes hours',()=>assert.equal(ctx.validRow(good).hours_worked,'8.00'));
test('Validation rejects impossible calendar date',()=>assert.throws(()=>ctx.validRow({...good,work_date:'2026-02-30'})));
test('Validation rejects timezone/time range',()=>assert.throws(()=>ctx.validRow({...good,login_time:'25:00:00'})));
test('Validation rejects reversed timestamps',()=>assert.throws(()=>ctx.validRow({...good,logout_time:'08:00:00'})));
test('Validation rejects inconsistent hours',()=>assert.throws(()=>ctx.validRow({...good,hours_worked:'7.00'})));
test('Validation rejects unsafe or negative IDs',()=>assert.throws(()=>ctx.validRow({...good,attendance_id:'1e10'})));
test('Validation rejects invalid email',()=>assert.throws(()=>ctx.validRow({...good,email:'not-an-email'})));
test('Validation rejects zero version',()=>assert.throws(()=>ctx.validRow({...good,source_version:'0'})));
console.log(count+' JavaScript contract tests passed');

function mcStub(initial){const props={...initial};return {getProperty:k=>props[k]??null,setProperty:(k,v)=>props[k]=v,props};}
for(const limit of [50,150,600,1000]){test('batch limit '+limit+' extraction/CSV/chunk contract',()=>{const m=mcStub({'batch.limit':String(limit),'http.status':'200','http.response':header+'\n'+Array.from({length:limit},(_,i)=>row.replace(/^1,/,String(i+1)+',')).join('\n')});ctx.batchExtract(m);assert.equal(m.props['http.path'],'/attendance/pending.csv?limit='+limit);ctx.batchParse(m);assert.equal(m.props['batch.valid'],'true');assert.equal(Number(m.props['batch.count']),limit);let processed=0;while(processed<limit){m.props['batch.index']=String(processed);ctx.chunkStart(m);const end=Number(m.props['batch.chunk.end']);assert(end>processed&&end-processed<=32);processed=end;}assert.equal(processed,limit);});}
test('over-limit CSV rejected',()=>{const m=mcStub({'batch.limit':'150','http.status':'200','http.response':header+'\n'+Array(151).fill(row).join('\n')});ctx.batchExtract(m);ctx.batchParse(m);assert.equal(m.props['batch.valid'],'false');});
test('targeted recovery uses one record',()=>{const m=mcStub({'batch.limit':'150','recovery.id':'42'});ctx.batchExtract(m);assert.equal(m.props['http.path'],'/attendance/pending.csv?limit=1&attendance_id=42');});
test('invalid batch size rejected',()=>{assert.throws(()=>ctx.batchExtract(mcStub({'batch.limit':'1001'})));});
console.log(count+' total JavaScript contract tests passed');

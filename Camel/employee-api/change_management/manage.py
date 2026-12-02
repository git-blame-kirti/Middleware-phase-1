"""Offline release control and read-only Camel evidence collector for the local POC."""
from pathlib import Path
from datetime import datetime, timezone
import difflib
import hashlib
import html
import json
import re
import socket
import time
import webbrowser
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PROFILES = Path(__file__).resolve().parent
CAMEL = ROOT / 'integrations' / 'camel'
EVIDENCE = CAMEL / 'evidence'
OUTPUT = ROOT / 'change_management' / 'evidence'
CONTRACT = ('employee.xml.ftl', 'employee.xsd', 'integration.camel.yaml')
FILES = ('application.properties',) + CONTRACT
PHASES = {'baseline': ('v1', 50), 'updated': ('v2', 150), 'rollback': ('v1', 50)}
FIELDS = ('EmployeeId', 'FullName', 'Email', 'Department', 'Designation', 'Status')
RUN = re.compile(r'[A-Za-z0-9_-]{1,128}')


def utc():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def normalized(data):
    return data.replace(b'\r\n', b'\n')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    temp.replace(path)


def state():
    p = OUTPUT / 'state.json'
    return read_json(p) if p.exists() else {'history': [], 'captures': {}}


def port_active():
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(('127.0.0.1', 8080)) == 0


def change_limit(data, limit):
    pattern = rb'(?m)^(\s*batch\.limit\s*=)[^\r\n]*'
    result, count = re.subn(pattern, lambda m: m.group(1) + str(limit).encode(), data)
    if count != 1:
        raise ValueError('Expected exactly one batch.limit property; inspect application.properties.')
    return result


def apply(phase):
    if port_active():
        raise RuntimeError('Stop Camel (Ctrl+C in its terminal) before applying any change. Leave all other services running.')
    version, limit = PHASES[phase]
    old = {name: (CAMEL / name).read_bytes() for name in FILES}
    # Never silently overwrite locally customized route/schema/template files.
    for name in CONTRACT:
        if not any(normalized(old[name]) == normalized((PROFILES / v / name).read_bytes()) for v in ('v1', 'v2')):
            raise ValueError(f'{name} differs from both supplied profiles. Back up/reconcile your custom changes first.')
    new = {name: (PROFILES / version / name).read_bytes() for name in CONTRACT}
    new['application.properties'] = change_limit(old['application.properties'], limit)
    st = state()
    if phase != 'baseline' and 'baseline' not in st['captures']:
        raise ValueError('Capture baseline evidence first.')
    if phase == 'rollback' and 'updated' not in st['captures']:
        raise ValueError('Capture updated evidence first.')
    backup = OUTPUT / 'backups' / (str(time.time_ns()) + '-' + phase)
    backup.mkdir(parents=True)
    for name, data in old.items():
        (backup / name).write_bytes(data)
    changed = []
    try:
        for name in FILES:
            if normalized(old[name]) != normalized(new[name]):
                temp = CAMEL / (name + '.cm-tmp')
                temp.write_bytes(new[name])
                temp.replace(CAMEL / name)
                changed.append(name)
        entry = {'phase': phase, 'version': version, 'limit': limit, 'applied_at': utc(), 'epoch': time.time(),
                 'changed_files': changed, 'backup': str(backup.relative_to(ROOT)),
                 'hashes': {name: digest((CAMEL/name).read_bytes()) for name in FILES}}
        # A new baseline starts a fresh comparison; backups/history remain intact.
        if phase == 'baseline':
            st['captures'] = {}
        elif phase == 'updated':
            st['captures'].pop('updated', None)
            st['captures'].pop('rollback', None)
        else:
            st['captures'].pop('rollback', None)
        st['history'].append(entry)
        write_json(OUTPUT/'state.json', st)
    except Exception:
        for name in changed:
            (CAMEL/name).write_bytes(old[name])
        raise
    return entry


def load_run(run_id, stage, employee_id=None):
    if not RUN.fullmatch(run_id):
        raise ValueError('Invalid run ID')
    payloads = EVIDENCE/'payloads'
    paths = {k: payloads / f'employee-{run_id}-{suffix}' for k, suffix in [('source','source.json'),('xml','outbound.xml'),('readback','readback.json')]}
    if any(p.stat().st_mtime < stage['epoch'] for p in paths.values()):
        raise ValueError('Run predates the applied profile')
    raw = {k: p.read_text(encoding='utf-8') for k,p in paths.items()}
    src = json.loads(raw['source'])['data']
    record = int(src['id'])
    if employee_id is not None and record != employee_id:
        raise ValueError('Different employee')
    xml = ET.fromstring(raw['xml'])
    mapped = {child.tag: child.text for child in xml}
    dst = json.loads(raw['readback'])
    expected = dict(zip(FIELDS, [str(src['id']),src['full_name'],src['email'],src['department_name'],src['designation'],src['status']]))
    if xml.tag != 'EmployeeRecord' or any(mapped.get(k) != str(v) or str(dst.get(k)) != str(v) for k,v in expected.items()):
        raise ValueError('Source, XML and destination fields do not match')
    v2 = stage['version'] == 'v2'
    if list(mapped) != list(FIELDS) + (['EmployeeCode'] if v2 else []):
        raise ValueError('Wrong XML contract for this phase')
    if v2 and (mapped.get('EmployeeCode') != f'EMP-{record}' or dst.get('EmployeeCode') != f'EMP-{record}'):
        raise ValueError('EmployeeCode not verified')
    if stage['phase'] == 'baseline' and 'EmployeeCode' in dst:
        raise ValueError('Employee already enriched; choose another employee for a clean V1 baseline')
    if stage['phase'] == 'rollback' and dst.get('EmployeeCode') != f'EMP-{record}':
        raise ValueError('Rollback did not preserve previously enriched code')
    return {'employee_id': record, 'run_id': run_id, 'source_fields': expected, 'payloads': raw, 'readback_code': dst.get('EmployeeCode')}


def employee_runs(stage, employee_id=None):
    events = sorted((EVIDENCE/'events').glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in events:
        if path.stat().st_mtime < stage['epoch']:
            break
        try:
            event = read_json(path)
            if (event.get('kind'),event.get('stage'),event.get('status')) != ('EMPLOYEE','SOURCE_ACK','SUCCESS'):
                continue
            yield load_run(event['run_id'], stage, employee_id)
        except (OSError, ValueError, KeyError, TypeError, ET.ParseError):
            continue


def batch_run(stage):
    for path in sorted(EVIDENCE.glob('attendance-*.json'), key=lambda p:p.stat().st_mtime, reverse=True):
        if path.stat().st_mtime < stage['epoch']:
            break
        try:
            summary = read_json(path)['summary']
            if summary['trigger'] != 'MANUAL':
                continue
            # Ordinary batch must have selected the full configured limit if enough rows existed.
            extracted, pending = int(summary['extracted']), int(summary['pending_at_extraction'])
            if extracted != min(stage['limit'], pending) or extracted <= 0:
                continue
            run_id = summary['run_id']
            if not RUN.fullmatch(run_id) or not (EVIDENCE/'payloads'/f'batch-{run_id}-source.csv').is_file():
                continue
            return {'summary': summary, 'full_limit_demonstrated': extracted == stage['limit']}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def capture():
    st = state()
    if not st['history']:
        raise ValueError('Apply baseline first.')
    stage = st['history'][-1]
    if any(digest((CAMEL/name).read_bytes()) != sha for name,sha in stage['hashes'].items()):
        raise ValueError('Runtime files changed since profile was applied; reapply before capturing.')
    baseline = st['captures'].get('baseline')
    employee_id = baseline['employee']['employee_id'] if stage['phase'] != 'baseline' and baseline else None
    employee = next(employee_runs(stage, employee_id), None)
    if not employee:
        raise ValueError('No eligible successful employee run since profile application. Use an un-enriched employee for baseline, then the same unchanged employee for later phases.')
    if baseline and stage['phase'] != 'baseline' and employee['source_fields'] != baseline['employee']['source_fields']:
        raise ValueError('Employee business fields changed since baseline; comparison is not controlled.')
    batch = batch_run(stage)
    st['captures'][stage['phase']] = {'stage': stage, 'captured_at': utc(), 'employee': employee, 'batch': batch}
    write_json(OUTPUT/'state.json',st)
    return st['captures'][stage['phase']]


def esc(value):
    return html.escape(str(value))


def report():
    st = state()
    captures = st['captures']
    if not captures:
        raise ValueError('Capture at least one actual run first.')
    out = ['<!doctype html><html lang="en"><meta charset="utf-8"><title>POC 04 | Change management evidence</title>',
           '<style>body{font:15px/1.5 system-ui,sans-serif;color:#20252b;max-width:1100px;margin:40px auto;padding:0 24px}h1{font-size:30px}h2{font-size:22px;margin-top:32px}table{border-collapse:collapse;width:100%}th,td{padding:10px;text-align:left;border-bottom:1px solid #cdd2d8;vertical-align:top}th{background:#f2f4f6}pre{background:#f4f5f6;padding:16px;white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}details{margin:12px 0}small{color:#555}section{break-inside:avoid}@media print{body{margin:0}details{display:block}}</style>',
           '<h1>POC 04 — Change management</h1><p>Apache Camel · Local synthetic HR integration · Recorded evidence, not simulated results</p>',
           '<h2>Change requests</h2><table><tr><th>Request</th><th>Baseline</th><th>Updated</th><th>Rollback</th></tr><tr><td>CR-01 · Batch limit</td><td>50</td><td>150</td><td>50</td></tr><tr><td>CR-02 · XML contract</td><td>6 fields</td><td>7 fields (EmployeeCode)</td><td>6 fields; enriched destination retained</td></tr></table>',
           '<h2>Observed results</h2><table><tr><th>Measure</th><th>Baseline</th><th>Updated</th><th>Rollback</th></tr>']
    def cell(phase, fn):
        return esc(fn(captures[phase])) if phase in captures else 'Not captured'
    def batch_value(c, key):
        return c['batch']['summary'].get(key,'Not recorded') if c['batch'] else 'No qualifying batch evidence'
    for title, fn in [('Profile applied (UTC)',lambda c:c['stage']['applied_at']),('Employee ID',lambda c:c['employee']['employee_id']),('Employee run ID',lambda c:c['employee']['run_id']),('Source acknowledgement',lambda c:'SUCCESS (recorded event)'),('Outbound XML EmployeeCode',lambda c: ET.fromstring(c['employee']['payloads']['xml']).findtext('EmployeeCode') or 'Absent'),('Destination readback code',lambda c:c['employee']['readback_code'] or 'Absent'),('Configured batch limit',lambda c:c['stage']['limit']),('Batch run ID',lambda c:batch_value(c,'run_id')),('Pending at extraction',lambda c:batch_value(c,'pending_at_extraction')),('Rows extracted',lambda c:batch_value(c,'extracted')),('Batch result',lambda c:batch_value(c,'status')),('Created / updated / replayed',lambda c:' / '.join(str(batch_value(c,k)) for k in ('created','updated','already_applied'))),('Rejected / conflicts / failed / deferred',lambda c:' / '.join(str(batch_value(c,k)) for k in ('rejected','conflicts','failed','deferred')))]:
        out.append('<tr><th>'+esc(title)+'</th>'+''.join('<td>'+cell(p,fn)+'</td>' for p in PHASES)+'</tr>')
    out.append('</table><p><small>Batch size is fully demonstrated only if the extracted count equals the configured limit. Partial delivery does not imply all extracted rows were acknowledged. No throughput, downtime or production superiority claim is made.</small></p>')
    if 'baseline' in captures and 'updated' in captures:
        before,after = (captures[p]['employee']['payloads']['xml'] for p in ('baseline','updated'))
        diff = '\n'.join(difflib.unified_diff(before.splitlines(),after.splitlines(),fromfile='V1 actual outbound XML',tofile='V2 actual outbound XML',lineterm=''))
        out.append('<h2>Actual outbound XML difference</h2><pre>'+esc(diff or 'No difference recorded')+'</pre>')
    for phase,c in captures.items():
        out.append('<section><h2>'+esc(phase.title())+' · actual payloads</h2><p>Captured '+esc(c['captured_at'])+'; employee run '+esc(c['employee']['run_id'])+'</p>')
        for key,label in [('source','Source JSON'),('xml','Outbound XML'),('readback','Destination readback')]:
            out.append('<details '+('open' if key=='xml' else '')+'><summary>'+label+'</summary><pre>'+esc(c['employee']['payloads'][key])+'</pre></details>')
        out.append('</section>')
    out.append('<h2>Implementation scope</h2><p>CR-01 changes application.properties only. CR-02 changes the Camel mapping, XSD, route verification and compatible destination receiver. The compatible destination stays deployed during rollback. No UI, source API or database schema change.</p><h2>Release history</h2><table><tr><th>Phase</th><th>Applied at UTC</th><th>Files replaced</th><th>Backup</th></tr>')
    for row in st['history']:
        out.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in (row['phase'],row['applied_at'],', '.join(row['changed_files']) or 'Already at requested version',row['backup']))+'</tr>')
    out.append('</table><p><small>Generated from local Camel payloads, SUCCESS events and completed batch reports. The report contains synthetic employee data; keep within the local evaluation environment.</small></p></html>')
    p = OUTPUT/'POC04-evidence.html'
    p.write_text('\n'.join(out),encoding='utf-8')
    return p


def main():
    while True:
        print('\nPOC 04 | CHANGE MANAGEMENT\n1 Apply baseline (V1 / 50)\n2 Apply change (V2 / 150)\n3 Apply rollback (V1 / 50)\n4 Capture actual run evidence\n5 Open comparison report\n6 Show current configuration\n0 Exit')
        try:
            choice = input('Select: ').strip()
            if choice == '0': return
            if choice in ('1','2','3'):
                entry = apply({'1':'baseline','2':'updated','3':'rollback'}[choice])
                print(f"Applied {entry['phase']}: {entry['version']}, batch limit {entry['limit']}. Start Camel using start-camel.cmd; refresh existing UI.")
            elif choice == '4':
                c = capture()
                print('Captured employee',c['employee']['employee_id'],'run',c['employee']['run_id'])
                print('Batch run:', c['batch']['summary']['run_id'] if c['batch'] else 'Not captured; execute an ordinary batch and capture again.')
                print('Keep this employee ID for the remaining phases.')
            elif choice == '5':
                p = report(); print(p); webbrowser.open(p.resolve().as_uri())
            elif choice == '6':
                print((CAMEL/'application.properties').read_text(encoding='utf-8').split('batch.limit=',1)[-1].splitlines()[0], 'records per batch')
                print('Mapping:', 'V2' if b'EmployeeCode' in (CAMEL/'employee.xml.ftl').read_bytes() else 'V1')
            else: print('Unknown option.')
        except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
            print('NOT COMPLETED:',exc)


if __name__ == '__main__':
    main()

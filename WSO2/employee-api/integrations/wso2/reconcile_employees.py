"""One-time source checkpoint reconciliation; no destination writes or attendance changes."""
import argparse
import json
import os
import httpx
from sqlalchemy import text

FIELDS = {'EmployeeId': 'id', 'FullName': 'full_name', 'Email': 'email',
          'Department': 'department_name', 'Designation': 'designation', 'Status': 'status'}


def classify(row, response):
    if response.status_code == 404:
        return 'MISSING'
    response.raise_for_status()
    if response.status_code != 200:
        raise RuntimeError('Unexpected destination readback status')
    data = response.json()
    if not isinstance(data, dict) or not all(k in data and isinstance(data[k], str) for k in FIELDS):
        raise RuntimeError('Unexpected destination employee payload; reconciliation aborted')
    if any(str(row[v]) != data[k] for k, v in FIELDS.items()):
        return 'MISMATCH'
    if 'EmployeeCode' in data and data['EmployeeCode'] != f"EMP-{row['id']}":
        return 'MISMATCH'
    return 'MATCH'


def reconcile(engine, readback, apply=False):
    report = {'mode': 'APPLY' if apply else 'PREVIEW', 'retained_synced': [],
              'missing_destination': [], 'mismatched_destination': [], 'changed_to_pending': []}
    with engine.begin() as conn:
        # Block concurrent source employee writes during inspection and commit.
        if conn.dialect.name == 'postgresql':
            conn.execute(text('LOCK TABLE employees, departments IN SHARE ROW EXCLUSIVE MODE'))
        rows = conn.execute(text('SELECT e.id,e.full_name,e.email,d.name AS department_name,e.designation,e.status '
                                 'FROM employees e JOIN departments d ON d.id=e.department_id '
                                 "WHERE e.sync_status='SYNCED' ORDER BY e.id")).mappings().all()
        for row in rows:
            result = classify(row, readback(row['id']))
            key = {'MATCH': 'retained_synced', 'MISSING': 'missing_destination', 'MISMATCH': 'mismatched_destination'}[result]
            report[key].append(row['id'])
        # All target reads must succeed before any change is made.
        if apply:
            for rid in report['missing_destination'] + report['mismatched_destination']:
                result = conn.execute(text("UPDATE employees SET sync_status='PENDING', updated_at=CURRENT_TIMESTAMP "
                                           "WHERE id=:id AND sync_status='SYNCED'"), {'id': rid})
                if result.rowcount != 1:
                    raise RuntimeError('Concurrent checkpoint change; transaction rolled back')
                report['changed_to_pending'].append(rid)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    import utils
    with httpx.Client(base_url=os.environ['WSO2_TARGET_URL'], timeout=10, trust_env=False) as client:
        def authenticate():
            token = client.post('/oauth/token', data={'grant_type': 'client_credentials',
                'client_id': os.environ['WSO2_TARGET_CLIENT_ID'], 'client_secret': os.environ['WSO2_TARGET_CLIENT_SECRET']})
            token.raise_for_status()
            client.headers['Authorization'] = 'Bearer ' + token.json()['access_token']
        authenticate()
        # Check the registry before treating individual 404s as missing records.
        registry = client.get('/registry/employees'); registry.raise_for_status()
        ids = registry.json()['employee_ids']
        if not isinstance(ids, list) or not all(type(i) is int for i in ids):
            raise RuntimeError('Unexpected destination registry response')
        def readback(rid):
            response = client.get(f'/registry/employees/{rid}')
            if response.status_code == 401:
                authenticate(); response = client.get(f'/registry/employees/{rid}')
            if response.status_code == 404 and rid in ids:
                raise RuntimeError('Destination registry changed during reconciliation; rerun while idle')
            return response
        print(json.dumps(reconcile(utils.engine, readback, args.apply), indent=2))

if __name__ == '__main__':
    main()

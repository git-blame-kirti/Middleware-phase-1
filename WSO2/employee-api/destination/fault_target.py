"""Preconfigured synthetic downstream incidents, never controlled by the operator.
Each rule is consumed only by matching authenticated POSTs. No Camel decisions here.
Run a single worker; incident counters are process-local and reset on restart.
"""
import json
import logging
import os
from threading import Lock
from xml.etree import ElementTree as ET

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from .target_api import app as target_app, auth

logger = logging.getLogger('uvicorn.error')


def incident_plan(attendance_ids, employee_ids):
    """Reserve the first normal record; put retry-exhausting failure last.
    IDs must be in source extraction order. Never change source or target data.
    """
    rules = []
    for kind, ids in [('attendance', attendance_ids), ('employees', employee_ids)]:
        for index, status, count in [(1, 503, 2), (2, 401, 1), (3, 422, 1), (4, 503, 3)]:
            if index < len(ids):
                rules.append(dict(kind=kind, record_id=int(ids[index]), status=status, count=count))
    return rules


class FaultInjectionMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, rules=()):
        super().__init__(app)
        self.lock = Lock()
        self.rules = {}
        for r in rules:
            kind, rid, status, count = r['kind'], int(r['record_id']), int(r['status']), int(r['count'])
            if kind not in {'attendance','employees'} or rid <= 0 or status not in {401,422,503} or not 1 <= count <= 3:
                raise ValueError('Invalid synthetic incident rule')
            key = (kind, rid)
            if key in self.rules:
                raise ValueError('Duplicate incident rule')
            self.rules[key] = [status, count, 0]

    async def dispatch(self, request, call_next):
        kind = {'/registry/attendance':'attendance','/registry/employees':'employees'}.get(request.url.path)
        if request.method != 'POST' or not kind or not self.rules:
            return await call_next(request)
        try:
            # Do not consume a planned incident on a genuinely unauthorized request.
            auth(request.headers.get('Authorization',''))
        except HTTPException:
            return await call_next(request)
        raw = await request.body()
        try:
            if kind == 'attendance':
                value = json.loads(raw).get('attendance_id')
            else:
                if len(raw) > 16384 or b'<!' in raw:
                    return await call_next(request)
                value = ET.fromstring(raw).findtext('EmployeeId')
            if isinstance(value, bool) or not isinstance(value, (int,str)):
                return await call_next(request)
            rid = int(value)
        except (ValueError,TypeError,AttributeError,ET.ParseError):
            return await call_next(request)
        with self.lock:
            rule = self.rules.get((kind,rid))
            status = None
            if rule and rule[1] > 0:
                rule[1] -= 1
                rule[2] += 1
                status, attempt = rule[0], rule[2]
        if status is not None:
            logger.warning('SEEDED_INCIDENT kind=%s record=%s http=%s occurrence=%s',kind,rid,status,attempt)
            details = {503:'Synthetic downstream service unavailable',401:'Synthetic downstream authentication challenge',422:'Synthetic downstream business validation rejection'}
            headers = {'WWW-Authenticate':'Bearer'} if status == 401 else None
            return JSONResponse({'detail':details[status]}, status_code=status, headers=headers)
        return await call_next(request)


app = FaultInjectionMiddleware(target_app, rules=json.loads(os.getenv('LAB_SEEDED_INCIDENTS','[]')))

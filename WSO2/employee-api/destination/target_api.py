"""Synthetic downstream employee registry. Not Oracle Fusion and not production auth."""
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
import sqlite3
from datetime import date, time, datetime, timedelta, timezone
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pathlib import Path
from xml.etree import ElementTree as ET

import jwt
from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Synthetic Destination Registry", version="2.0")
LEGACY_FIELDS = ("EmployeeId", "FullName", "Email", "Department", "Designation", "Status")
FIELDS = LEGACY_FIELDS + ("EmployeeCode",)

def db_path():
    return Path(os.getenv("LAB_TARGET_DB", str(Path(__file__).parent / "state" / "destination.sqlite3")))

@contextmanager
def db():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    try:
        with con:
            con.execute("CREATE TABLE IF NOT EXISTS records (employee_id INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL, created_at TEXT NOT NULL)")
            con.execute("CREATE TABLE IF NOT EXISTS attendance (attendance_id INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL, created_at TEXT NOT NULL)")
            # Additive migration for existing SQLite files, serialized against concurrent startup.
            con.execute("BEGIN IMMEDIATE")
            if "source_version" not in {r[1] for r in con.execute("PRAGMA table_info(attendance)")}:
                con.execute("ALTER TABLE attendance ADD COLUMN source_version INTEGER NOT NULL DEFAULT 0")
            con.commit()
            yield con
    finally:
        con.close()

def secret():
    return os.getenv("LAB_TARGET_JWT_SECRET", "synthetic-target-signing-key-local-only-2026")

def auth(authorization: str = Header(default="")):
    try:
        scheme, token = authorization.split(" ", 1)
        if scheme.lower() != "bearer":
            raise ValueError()
        claims = jwt.decode(token, secret(), algorithms=["HS256"], audience="employee-destination", issuer="lab-target", options={"require": ["exp", "sub", "aud", "iss"]})
        if claims["sub"] != os.getenv("LAB_TARGET_CLIENT_ID", "lab-destination") or claims.get("scope") != "registry":
            raise ValueError()
    except (ValueError, jwt.InvalidTokenError):
        raise HTTPException(401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"})

@app.get("/health")
def health():
    with db() as con:
        con.execute("SELECT 1").fetchone()
    return {"status": "UP", "database": "UP", "mode": "synthetic-local"}

@app.post("/oauth/token")
def token(grant_type: str = Form(...), client_id: str = Form(...), client_secret: str = Form(...)):
    if grant_type != "client_credentials":
        raise HTTPException(400, "Unsupported grant type")
    if not (hmac.compare_digest(client_id.encode(), os.getenv("LAB_TARGET_CLIENT_ID", "lab-destination").encode()) and hmac.compare_digest(client_secret.encode(), os.getenv("LAB_TARGET_CLIENT_SECRET", "lab-destination-secret").encode())):
        raise HTTPException(401, "Invalid client credentials")
    now = datetime.now(timezone.utc)
    access = jwt.encode({"sub": client_id, "iss": "lab-target", "aud": "employee-destination", "scope": "registry", "iat": now, "exp": now + timedelta(minutes=10)}, secret(), algorithm="HS256")
    return JSONResponse({"access_token": access, "token_type": "Bearer", "expires_in": 600}, headers={"Cache-Control": "no-store"})

@app.post("/registry/employees", dependencies=[Depends(auth)])
async def create(request: Request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/xml":
        raise HTTPException(415, "Expected application/xml")
    raw = await request.body()
    if len(raw) > 16384 or b"<!" in raw:
        raise HTTPException(400, "Invalid XML document")
    try:
        root = ET.fromstring(raw)
        tags = [c.tag for c in root]
        # Both six-field v1 and seven-field v2 are accepted during migration.
        fields = FIELDS if "EmployeeCode" in tags else LEGACY_FIELDS
        if root.tag != "EmployeeRecord" or len(tags) != len(fields) or set(tags) != set(fields) or root.attrib or any(c.attrib or len(c) for c in root):
            raise ValueError()
        payload = {k: (root.findtext(k) or "").strip() for k in fields}
        emp_id = int(payload["EmployeeId"])
        if emp_id <= 0 or not all(payload.values()) or "@" not in payload["Email"] or payload["Status"] not in {"ACTIVE", "INACTIVE", "ON_LEAVE"}:
            raise ValueError()
        payload["EmployeeId"] = str(emp_id)
        if "EmployeeCode" in payload and payload["EmployeeCode"] != f"EMP-{emp_id}":
            raise ValueError()
    except (ET.ParseError, ValueError):
        raise HTTPException(400, "Invalid employee XML contract")
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        old = con.execute("SELECT payload,digest FROM records WHERE employee_id=?", (emp_id,)).fetchone()
        if old:
            old_payload = json.loads(old[0])
            if old[1] == digest:
                return JSONResponse({"employee_id": emp_id, "result": "ALREADY_APPLIED"}, status_code=200)
            # Only additive enrichment is allowed; existing business data must match.
            if {k: old_payload.get(k) for k in LEGACY_FIELDS} != {k: payload[k] for k in LEGACY_FIELDS}:
                raise HTTPException(409, "Employee identifier already exists with different data")
            if set(old_payload) == set(LEGACY_FIELDS) and set(payload) == set(FIELDS):
                con.execute("UPDATE records SET payload=?,digest=? WHERE employee_id=?", (canonical, digest, emp_id))
                return JSONResponse({"employee_id": emp_id, "result": "UPDATED"}, status_code=200)
            # A legacy client can replay an enriched record without erasing its code.
            if set(old_payload) == set(FIELDS) and set(payload) == set(LEGACY_FIELDS) and old_payload["EmployeeCode"] == f"EMP-{emp_id}":
                return JSONResponse({"employee_id": emp_id, "result": "ALREADY_APPLIED"}, status_code=200)
            raise HTTPException(409, "Employee identifier already exists with different data")
        con.execute("INSERT INTO records VALUES (?, ?, ?, ?)", (emp_id, canonical, digest, datetime.now(timezone.utc).isoformat()))
    return JSONResponse({"employee_id": emp_id, "result": "CREATED"}, status_code=201)

@app.get("/registry/employees/{employee_id}", dependencies=[Depends(auth)])
def read(employee_id: int):
    with db() as con:
        row = con.execute("SELECT payload FROM records WHERE employee_id=?", (employee_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Employee not found")
    return json.loads(row[0])

@app.get("/registry/employees", dependencies=[Depends(auth)])
def list_records():
    with db() as con:
        ids = [r[0] for r in con.execute("SELECT employee_id FROM records ORDER BY employee_id")]
    return {"total": len(ids), "employee_ids": ids}


class AttendanceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_version: int | None = Field(default=None, gt=0, le=9223372036854775807)
    attendance_id: int = Field(gt=0)
    employee_id: int = Field(gt=0)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    work_date: date
    login_time: time
    logout_time: time
    hours_worked: Decimal = Field(ge=0, le=24, max_digits=4, decimal_places=2)

    @model_validator(mode="after")
    def validate_times(self):
        if self.login_time.tzinfo or self.logout_time.tzinfo or self.logout_time <= self.login_time:
            raise ValueError("Expected local times with logout after login")
        actual = Decimal(str((datetime.combine(self.work_date, self.logout_time) - datetime.combine(self.work_date, self.login_time)).total_seconds())) / Decimal(3600)
        if abs(actual - self.hours_worked) > Decimal("0.01"):
            raise ValueError("hours_worked is inconsistent with timestamps")
        return self

@app.post("/registry/attendance", dependencies=[Depends(auth)], status_code=201)
def create_attendance(record: AttendanceRecord):
    payload = record.model_dump(mode="json", exclude={"source_version"})
    payload["hours_worked"] = format(record.hours_worked.quantize(Decimal("0.01")), "f")
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        old = con.execute("SELECT digest,source_version FROM attendance WHERE attendance_id=?", (record.attendance_id,)).fetchone()
        version = record.source_version
        result = "CREATED"
        if old:
            old_digest, old_version = old
            if version is None:
                if old_digest != digest:
                    raise HTTPException(409, "Attendance identifier already exists with different data")
                return JSONResponse({"attendance_id":record.attendance_id,"result":"ALREADY_APPLIED"},status_code=200)
            if version < old_version or (version == old_version and old_digest != digest):
                raise HTTPException(409, "Stale or conflicting source version")
            if old_version == 0 and old_digest != digest:
                raise HTTPException(409, "Legacy record differs; reconcile before adopting a source version")
            result = "ALREADY_APPLIED" if old_digest == digest else "UPDATED"
            if version > old_version:
                con.execute("UPDATE attendance SET payload=?,digest=?,source_version=? WHERE attendance_id=?", (canonical,digest,version,record.attendance_id))
        else:
            con.execute("INSERT INTO attendance (attendance_id,payload,digest,created_at,source_version) VALUES (?,?,?,?,?)", (record.attendance_id,canonical,digest,datetime.now(timezone.utc).isoformat(),version or 0))
    ack = {"attendance_id":record.attendance_id,"result":result}
    if version is not None:
        ack["source_version"] = version
    return JSONResponse(ack,status_code=201 if result=="CREATED" else 200)

@app.get("/registry/attendance/{attendance_id}", dependencies=[Depends(auth)])
def read_attendance(attendance_id: int):
    with db() as con:
        row = con.execute("SELECT payload FROM attendance WHERE attendance_id=?", (attendance_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Attendance not found")
    return json.loads(row[0])

@app.get("/registry/attendance", dependencies=[Depends(auth)])
def list_attendance():
    with db() as con:
        count = con.execute("SELECT COUNT(*) FROM attendance").fetchone()[0]
    return {"total": count}

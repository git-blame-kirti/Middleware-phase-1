"""
utils.py - every function the API uses (config, auth, database work, CSV export).

ERROR HANDLING (the try/except layer #1)
  Every database function is wrapped by @handle_errors. It does the try/except once, in one place:
    - our own AppError (404, 409 ...)  -> passed through untouched
    - a database error (SQLAlchemy)    -> translated: duplicate -> 409, missing reference -> 400, DB down -> 500
    - anything unexpected              -> logged with full traceback, returned as a clean 500
  main.py adds layer #2 (try/except around each route) and layer #3 (global exception handlers).
"""
import csv
import hmac
import io
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, Optional

import jwt
from fastapi import Header
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DataError, IntegrityError, OperationalError, SQLAlchemyError

from schema import (
    AppError,
    BadRequestError,
    ConflictError,
    InternalServerError,
    NotFoundError,
    UnauthorizedError,
)

logger = logging.getLogger("employee_api")

# ---------------------------------------------------------------- configuration (all fake, all overridable)
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg2://hr_user:hr_pass@localhost:5433/hr_db")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-change-me-32-chars-minimum!!")
TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", "600"))
CLIENT_ID = os.getenv("CLIENT_ID", "mweval")
CLIENT_SECRET = os.getenv("CLIENT_SECRET", "secret")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.@-]{2,50}$")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)

# Friendly messages for the unique constraints named in init.sql
CONSTRAINT_MESSAGES = {
    "employees_email_key": "An employee with this email already exists",
    "departments_name_key": "A department with this name already exists",
    "uq_attendance_emp_day": "Attendance is already recorded for this employee on this date",
}


# ---------------------------------------------------------------- error translation
def translate_db_error(exc: SQLAlchemyError) -> AppError:
    """Turn a raw database error into one of our error classes."""
    if isinstance(exc, IntegrityError):
        orig = exc.orig
        code = getattr(orig, "pgcode", None)
        constraint = getattr(getattr(orig, "diag", None), "constraint_name", None)
        if code == "23505":  # unique_violation
            return ConflictError(CONSTRAINT_MESSAGES.get(constraint, "A record with the same unique value already exists"))
        if code == "23503":  # foreign_key_violation
            return BadRequestError("A referenced record (for example the department or employee) does not exist")
        return BadRequestError("The data violates a database rule")
    if isinstance(exc, DataError):
        return BadRequestError("A value is out of range or has the wrong type")
    if isinstance(exc, OperationalError):
        return InternalServerError("The database is currently unavailable")
    return InternalServerError("Unexpected database error")


def handle_errors(context: str):
    """Decorator = the try/except for a utils function. `context` names the operation in logs and messages."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except AppError:
                raise  # already one of ours
            except SQLAlchemyError as exc:
                logger.error("%s: database error: %s", context, exc)
                raise translate_db_error(exc) from exc
            except Exception as exc:
                logger.exception("%s: unexpected error", context)
                raise InternalServerError(f"{context} failed unexpectedly") from exc

        return wrapper

    return decorator


# ---------------------------------------------------------------- authentication (OAuth2 client-credentials + username)
def authenticate_client(grant_type: str, client_id: str, client_secret: str) -> None:
    if grant_type != "client_credentials":
        raise BadRequestError("grant_type must be 'client_credentials'")
    ok_id = hmac.compare_digest(client_id.encode(), CLIENT_ID.encode())
    ok_secret = hmac.compare_digest(client_secret.encode(), CLIENT_SECRET.encode())
    if not (ok_id and ok_secret):
        raise UnauthorizedError("Invalid client credentials")


def create_access_token(client_id: str, ttl_seconds: Optional[int] = None) -> tuple:
    ttl = TOKEN_TTL_SECONDS if ttl_seconds is None else ttl_seconds
    now = datetime.now(timezone.utc)
    payload = {"sub": client_id, "scope": "employees", "iat": now, "exp": now + timedelta(seconds=ttl)}
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256"), ttl


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise UnauthorizedError("Access token has expired - request a new one")
    except jwt.InvalidTokenError:
        raise UnauthorizedError("Invalid access token")


def require_auth(
    authorization: Optional[str] = Header(default=None),
    x_username: Optional[str] = Header(default=None),
) -> str:
    """FastAPI dependency used by every protected endpoint. Returns the username.
    Order: token first (401), then username (400)."""
    try:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise UnauthorizedError("Missing bearer token. Send 'Authorization: Bearer <token>'")
        decode_access_token(authorization[7:].strip())
        if not x_username:
            raise BadRequestError("The X-Username header is required on every request")
        if not USERNAME_PATTERN.match(x_username):
            raise BadRequestError("X-Username must be 2-50 characters: letters, digits, _ . @ -")
        return x_username
    except AppError:
        raise
    except Exception as exc:
        logger.exception("Authentication check failed unexpectedly")
        raise InternalServerError("Authentication check failed unexpectedly") from exc


# ---------------------------------------------------------------- small helpers
def _rows(result) -> list:
    return [dict(r) for r in result.mappings().all()]


EMPLOYEE_SELECT = (
    "SELECT e.id, e.full_name, e.email, e.department_id, d.name AS department_name, e.designation, "
    "e.status, e.sync_status, e.created_at, e.updated_at "
    "FROM employees e JOIN departments d ON d.id = e.department_id"
)
ATTENDANCE_SELECT = (
    "SELECT a.id, a.employee_id, e.email, e.full_name, a.work_date, a.login_time, a.logout_time, a.created_at "
    "FROM attendance_logs a JOIN employees e ON e.id = a.employee_id"
)
# Whitelist of columns PATCH/PUT may touch. Column names are NEVER taken from the client's input.
EMPLOYEE_COLUMNS = ("full_name", "email", "department_id", "designation", "status", "sync_status")


# ---------------------------------------------------------------- health
@handle_errors("Health check")
def check_database() -> bool:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True


# ---------------------------------------------------------------- departments
@handle_errors("List departments")
def list_departments() -> list:
    with engine.connect() as conn:
        return _rows(conn.execute(text("SELECT id, name, created_at FROM departments ORDER BY id")))


@handle_errors("Create department")
def create_department(name: str) -> dict:
    with engine.begin() as conn:
        row = conn.execute(
            text("INSERT INTO departments (name) VALUES (:name) RETURNING id, name, created_at"), {"name": name}
        ).mappings().one()
    return dict(row)


# ---------------------------------------------------------------- employees
@handle_errors("List employees")
def list_employees(limit: int, offset: int, department_id: Optional[int] = None,
                   status: Optional[str] = None, sync_status: Optional[str] = None) -> tuple:
    where, params = [], {}
    if department_id is not None:
        where.append("e.department_id = :department_id")
        params["department_id"] = department_id
    if status is not None:
        where.append("e.status = :status")
        params["status"] = status
    if sync_status is not None:
        where.append("e.sync_status = :sync_status")
        params["sync_status"] = sync_status
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with engine.connect() as conn:
        total = conn.execute(text("SELECT COUNT(*) FROM employees e" + clause), params).scalar_one()
        rows = _rows(conn.execute(
            text(EMPLOYEE_SELECT + clause + " ORDER BY e.id LIMIT :limit OFFSET :offset"),
            {**params, "limit": limit, "offset": offset},
        ))
    return rows, total


@handle_errors("Get employee")
def get_employee(employee_id: int) -> dict:
    with engine.connect() as conn:
        rows = _rows(conn.execute(text(EMPLOYEE_SELECT + " WHERE e.id = :id"), {"id": employee_id}))
    if not rows:
        raise NotFoundError(f"Employee {employee_id} not found")
    return rows[0]


@handle_errors("Create employee")
def create_employee(data: dict) -> dict:
    with engine.begin() as conn:
        new_id = conn.execute(
            text(
                "INSERT INTO employees (full_name, email, department_id, designation, status) "
                "VALUES (:full_name, :email, :department_id, :designation, :status) RETURNING id"
            ),
            data,
        ).scalar_one()
    return get_employee(new_id)


def _update_employee(employee_id: int, fields: dict) -> dict:
    """Shared by PUT and PATCH. Only whitelisted column names reach the SQL text."""
    columns = [c for c in fields if c in EMPLOYEE_COLUMNS]
    if not columns:
        raise BadRequestError("No updatable fields were provided")
    assignments = ", ".join(f"{c} = :{c}" for c in columns)
    with engine.begin() as conn:
        updated = conn.execute(
            text(f"UPDATE employees SET {assignments}, updated_at = now() WHERE id = :id RETURNING id"),
            {**{c: fields[c] for c in columns}, "id": employee_id},
        ).first()
    if updated is None:
        raise NotFoundError(f"Employee {employee_id} not found")
    return get_employee(employee_id)


@handle_errors("Replace employee")
def replace_employee(employee_id: int, data: dict) -> dict:
    return _update_employee(employee_id, data)


@handle_errors("Update employee")
def patch_employee(employee_id: int, fields: dict) -> dict:
    return _update_employee(employee_id, fields)


# ---------------------------------------------------------------- attendance
@handle_errors("List attendance")
def list_attendance(limit: int, offset: int, employee_id: Optional[int] = None, work_date: Optional[Any] = None) -> tuple:
    where, params = [], {}
    if employee_id is not None:
        where.append("a.employee_id = :employee_id")
        params["employee_id"] = employee_id
    if work_date is not None:
        where.append("a.work_date = :work_date")
        params["work_date"] = work_date
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with engine.connect() as conn:
        total = conn.execute(text("SELECT COUNT(*) FROM attendance_logs a" + clause), params).scalar_one()
        rows = _rows(conn.execute(
            text(ATTENDANCE_SELECT + clause + " ORDER BY a.work_date DESC, a.id LIMIT :limit OFFSET :offset"),
            {**params, "limit": limit, "offset": offset},
        ))
    return rows, total


@handle_errors("Create attendance")
def create_attendance(data: dict) -> dict:
    if data["logout_time"] == data["login_time"]:
        raise ConflictError("Login time and logout time are identical - this record cannot be accepted")
    if data["logout_time"] < data["login_time"]:
        raise BadRequestError("Logout time cannot be before login time")
    with engine.begin() as conn:
        new_id = conn.execute(
            text(
                "INSERT INTO attendance_logs (employee_id, work_date, login_time, logout_time) "
                "VALUES (:employee_id, :work_date, :login_time, :logout_time) RETURNING id"
            ),
            data,
        ).scalar_one()
        row = _rows(conn.execute(text(ATTENDANCE_SELECT + " WHERE a.id = :id"), {"id": new_id}))[0]
    return row


@handle_errors("Export attendance")
def build_attendance_csv() -> str:
    """CSV text for the middleware batch scenario (GET /attendance/export.csv)."""
    with engine.connect() as conn:
        rows = _rows(conn.execute(text(ATTENDANCE_SELECT + " ORDER BY a.work_date, a.id")))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["attendance_id", "employee_id", "email", "work_date", "login_time", "logout_time", "hours_worked"])
    for r in rows:
        start = datetime.combine(r["work_date"], r["login_time"])
        end = datetime.combine(r["work_date"], r["logout_time"])
        hours = round((end - start).total_seconds() / 3600, 2)
        writer.writerow([r["id"], r["employee_id"], r["email"], r["work_date"], r["login_time"], r["logout_time"], hours])
    return buffer.getvalue()

# Incremental attendance export: persistent per-row checkpoint, no timestamp watermark.
DELTA_COLUMNS = ["attendance_id", "employee_id", "email", "work_date", "login_time", "logout_time", "hours_worked", "source_version"]

@handle_errors("Export pending attendance")
def build_pending_attendance_csv(limit: int, attendance_id: Optional[int] = None):
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        counts = conn.execute(text("SELECT count(*) AS total, count(*) FILTER (WHERE sync_version > acked_version) AS pending FROM attendance_logs")).mappings().one()
        sql = "SELECT a.id, a.employee_id, e.email, a.work_date, a.login_time, a.logout_time, a.sync_version FROM attendance_logs a JOIN employees e ON e.id=a.employee_id WHERE a.sync_version > a.acked_version"
        params = {"limit": limit}
        if attendance_id is not None:
            sql += " AND a.id=:attendance_id"
            params["attendance_id"] = attendance_id
        sql += " ORDER BY a.last_sync_attempt NULLS FIRST,a.id LIMIT :limit"
        rows = conn.execute(text(sql), params).mappings().all()
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(DELTA_COLUMNS)
    for r in rows:
        hours = round((datetime.combine(r['work_date'],r['logout_time'])-datetime.combine(r['work_date'],r['login_time'])).total_seconds()/3600,2)
        writer.writerow([r['id'],r['employee_id'],r['email'],r['work_date'],r['login_time'],r['logout_time'],hours,r['sync_version']])
    return buffer.getvalue(), int(counts['total']), int(counts['pending'])

@handle_errors("Record attendance sync result")
def attendance_sync_result(attendance_id: int, version: int, success: bool):
    with engine.begin() as conn:
        row = conn.execute(text("SELECT sync_version,acked_version FROM attendance_logs WHERE id=:id FOR UPDATE"), {'id':attendance_id}).mappings().first()
        if row is None:
            raise NotFoundError("Attendance not found")
        if version > row['sync_version']:
            raise ConflictError("Unknown future source version")
        # Stale acknowledgements never clear a newer change. A failure never rolls back a successful ack.
        acknowledged = max(row['acked_version'],version) if success else row['acked_version']
        conn.execute(text("UPDATE attendance_logs SET acked_version=:ack,last_sync_attempt=CASE WHEN sync_version=:v THEN now() ELSE last_sync_attempt END WHERE id=:id"), {'id':attendance_id,'ack':acknowledged,'v':version})
        return {'attendance_id':attendance_id,'source_version':version,'acked_version':acknowledged,'pending':row['sync_version']>acknowledged}

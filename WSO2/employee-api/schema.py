"""
schema.py - the SHAPES used by the API.

  1. Enums and request models (what a client may send)        -> validated by Pydantic
  2. Error classes (400 / 401 / 404 / 409 / 500)               -> raised anywhere, turned into JSON in one place
  3. ApiResponse - the ONE class that builds every success and error response

Every response has the same envelope, so the middleware can parse them all the same way:

  success: {"status": "success", "code": 200, "message": "...", "data": ..., "username": "...", "timestamp": "..."}
  error  : {"status": "error",   "code": 409, "error": "CONFLICT", "message": "...", "details": ..., "username": "...", "timestamp": "..."}
"""
import re
from datetime import date, datetime, time, timezone
from enum import Enum
from typing import Any, Optional

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------- 1. enums and request models
class EmployeeStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    ON_LEAVE = "ON_LEAVE"


class SyncStatus(str, Enum):
    PENDING = "PENDING"  # not yet delivered by the middleware
    SYNCED = "SYNCED"  # delivered
    FAILED = "FAILED"  # middleware gave up after its retries


def _clean_text(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


def _clean_email(value: str) -> str:
    value = value.strip().lower()
    if not EMAIL_PATTERN.match(value):
        raise ValueError("must be a valid email address")
    return value


class DepartmentCreate(BaseModel):
    name: str = Field(max_length=100)

    _v_name = field_validator("name")(_clean_text)


class EmployeeCreate(BaseModel):
    """POST /employees"""

    full_name: str = Field(max_length=150)
    email: str = Field(max_length=254)
    department_id: int = Field(gt=0)
    designation: str = Field(max_length=100)
    status: EmployeeStatus = EmployeeStatus.ACTIVE

    _v_name = field_validator("full_name", "designation")(_clean_text)
    _v_email = field_validator("email")(_clean_email)


class EmployeePut(EmployeeCreate):
    """PUT /employees/{id} - FULL replacement: every field is required, including sync_status."""

    sync_status: SyncStatus


class EmployeePatch(BaseModel):
    """PATCH /employees/{id} - PARTIAL update: send only the fields you want to change."""

    full_name: Optional[str] = Field(default=None, max_length=150)
    email: Optional[str] = Field(default=None, max_length=254)
    department_id: Optional[int] = Field(default=None, gt=0)
    designation: Optional[str] = Field(default=None, max_length=100)
    status: Optional[EmployeeStatus] = None
    sync_status: Optional[SyncStatus] = None

    @field_validator("full_name", "designation")
    @classmethod
    def _text(cls, v):
        return None if v is None else _clean_text(v)

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        return None if v is None else _clean_email(v)

    @model_validator(mode="after")
    def _at_least_one_field(self):
        provided = {k for k in self.model_fields_set if getattr(self, k) is not None}
        if not provided:
            raise ValueError("send at least one field to change")
        return self


class AttendanceCreate(BaseModel):
    employee_id: int = Field(gt=0)
    work_date: date
    login_time: time
    logout_time: time


# ---------------------------------------------------------------- 2. error classes
class AppError(Exception):
    """Base for every error we raise on purpose. Subclasses only set status_code and error."""

    status_code = 500
    error = "INTERNAL_SERVER_ERROR"

    def __init__(self, message: str, details: Any = None):
        super().__init__(message)
        self.message = message
        self.details = details


class BadRequestError(AppError):  # 400 - the client sent something invalid
    status_code = 400
    error = "BAD_REQUEST"


class UnauthorizedError(AppError):  # 401 - no valid token
    status_code = 401
    error = "UNAUTHORIZED"


class NotFoundError(AppError):  # 404 - the record does not exist
    status_code = 404
    error = "NOT_FOUND"


class ConflictError(AppError):  # 409 - valid request, but it clashes with existing data (duplicates)
    status_code = 409
    error = "CONFLICT"


class InternalServerError(AppError):  # 500 - our fault (database down, bug)
    status_code = 500
    error = "INTERNAL_SERVER_ERROR"


# ---------------------------------------------------------------- 3. the response handler
class ApiResponse:
    """The single place that decides what a response looks like."""

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    @staticmethod
    def success(data: Any = None, message: str = "OK", status_code: int = 200,
                username: Optional[str] = None) -> JSONResponse:
        body = {
            "status": "success",
            "code": status_code,
            "message": message,
            "data": data,
            "username": username,
            "timestamp": ApiResponse._now(),
        }
        return JSONResponse(status_code=status_code, content=jsonable_encoder(body))

    @staticmethod
    def error(err: AppError, username: Optional[str] = None) -> JSONResponse:
        body = {
            "status": "error",
            "code": err.status_code,
            "error": err.error,
            "message": err.message,
            "details": err.details,
            "username": username,
            "timestamp": ApiResponse._now(),
        }
        return JSONResponse(status_code=err.status_code, content=jsonable_encoder(body))

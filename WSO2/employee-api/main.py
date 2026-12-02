"""
main.py - the app and the API wiring (routers + error handlers).

Run:      uvicorn main:app --reload --port 8000
Docs:     http://localhost:8000/docs   (Swagger UI - try every endpoint in the browser)

ERROR HANDLING LAYERS
  1. utils.py     @handle_errors   - database errors become 409 / 400 / 500
  2. this file    try/except in each route - anything unexpected becomes a clean 500
  3. this file    exception handlers below - AppError, bad input (400), unknown URL (404), last-resort 500
"""
import logging
import time
from datetime import date
from typing import Optional
from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, FastAPI, Form, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

import utils
from schema import (
    ApiResponse,
    AppError,
    AttendanceCreate,
    BadRequestError,
    DepartmentCreate,
    EmployeeCreate,
    EmployeePatch,
    EmployeePut,
    EmployeeStatus,
    InternalServerError,
    NotFoundError,
    SyncStatus,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("employee_api")

app = FastAPI(
    title="Employee API (mock source system)",
    description="Synthetic employee data for the middleware evaluation. REST + OAuth2 client-credentials. "
                "Send 'Authorization: Bearer <token>' AND 'X-Username: <name>' on every call except /health and /oauth/token.",
    version="1.0.0",
)

auth_router = APIRouter(tags=["auth"])
dept_router = APIRouter(prefix="/departments", tags=["departments"])
emp_router = APIRouter(prefix="/employees", tags=["employees"])
att_router = APIRouter(prefix="/attendance", tags=["attendance"])


# ---------------------------------------------------------------- global handlers (layer 3)
def _who(request: Request) -> Optional[str]:
    return request.headers.get("x-username")


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return ApiResponse.error(exc, _who(request))


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    """FastAPI would answer 422. This API answers 400, as agreed, with a readable list of what is wrong."""
    details = [
        {
            "field": ".".join(str(p) for p in e["loc"] if p not in ("body", "query", "path", "header")),
            "message": e["msg"],
        }
        for e in exc.errors()
    ]
    return ApiResponse.error(BadRequestError("The request is invalid", details), _who(request))


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        err = NotFoundError("Resource not found")
    elif exc.status_code >= 500:
        err = InternalServerError("Server error")
    else:
        err = BadRequestError(str(exc.detail))
        err.status_code = exc.status_code
    return ApiResponse.error(err, _who(request))


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return ApiResponse.error(InternalServerError("An unexpected error occurred"), _who(request))


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """One log line per request: who called what, the result, and how long it took."""
    started = time.perf_counter()
    response = await call_next(request)
    ms = int((time.perf_counter() - started) * 1000)
    logger.info("%s %s -> %s (%d ms) user=%s", request.method, request.url.path, response.status_code, ms, _who(request))
    return response


# ---------------------------------------------------------------- public endpoints
@app.get("/health", tags=["auth"])
def health():
    try:
        utils.check_database()
        return {"status": "UP", "database": "UP"}
    except AppError:
        return JSONResponse(status_code=503, content={"status": "DOWN", "database": "DOWN"})


@auth_router.post("/oauth/token")
def issue_token(
    grant_type: str = Form(...),
    client_id: str = Form(...),
    client_secret: str = Form(...),
    scope: Optional[str] = Form(default=None),
):
    """OAuth2 client-credentials. Standard response shape, so any middleware can use it without custom parsing."""
    try:
        utils.authenticate_client(grant_type, client_id, client_secret)
        token, ttl = utils.create_access_token(client_id)
        return JSONResponse(
            content={"access_token": token, "token_type": "Bearer", "expires_in": ttl, "scope": "employees"},
            headers={"Cache-Control": "no-store"},
        )
    except AppError:
        raise
    except Exception as exc:
        logger.exception("Token endpoint failed")
        raise InternalServerError("Could not issue a token") from exc


# ---------------------------------------------------------------- departments
@dept_router.get("")
def get_departments(username: str = Depends(utils.require_auth)):
    try:
        return ApiResponse.success(utils.list_departments(), "Departments retrieved", username=username)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("GET /departments failed")
        raise InternalServerError("Could not list departments") from exc


@dept_router.post("")
def post_department(body: DepartmentCreate, username: str = Depends(utils.require_auth)):
    try:
        return ApiResponse.success(utils.create_department(body.name), "Department created", 201, username)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("POST /departments failed")
        raise InternalServerError("Could not create the department") from exc


# ---------------------------------------------------------------- employees
@emp_router.get("")
def get_employees(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    department_id: Optional[int] = Query(None, gt=0),
    status: Optional[EmployeeStatus] = None,
    sync_status: Optional[SyncStatus] = None,
    username: str = Depends(utils.require_auth),
):
    """List with paging and filters. The middleware's main read: ?sync_status=PENDING&limit=50"""
    try:
        items, total = utils.list_employees(
            limit, offset, department_id,
            status.value if status else None,
            sync_status.value if sync_status else None,
        )
        data = {"items": items, "total": total, "limit": limit, "offset": offset}
        return ApiResponse.success(data, "Employees retrieved", username=username)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("GET /employees failed")
        raise InternalServerError("Could not list employees") from exc


@emp_router.get("/{employee_id}")
def get_one_employee(employee_id: int, username: str = Depends(utils.require_auth)):
    try:
        return ApiResponse.success(utils.get_employee(employee_id), "Employee retrieved", username=username)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("GET /employees/%s failed", employee_id)
        raise InternalServerError("Could not retrieve the employee") from exc


@emp_router.post("")
def post_employee(body: EmployeeCreate, username: str = Depends(utils.require_auth)):
    try:
        employee = utils.create_employee(body.model_dump(mode="json"))
        return ApiResponse.success(employee, "Employee created", 201, username)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("POST /employees failed")
        raise InternalServerError("Could not create the employee") from exc


@emp_router.put("/{employee_id}")
def put_employee(employee_id: int, body: EmployeePut, username: str = Depends(utils.require_auth)):
    """FULL replacement - every field required."""
    try:
        employee = utils.replace_employee(employee_id, body.model_dump(mode="json"))
        return ApiResponse.success(employee, "Employee replaced", username=username)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("PUT /employees/%s failed", employee_id)
        raise InternalServerError("Could not replace the employee") from exc


@emp_router.patch("/{employee_id}")
def patch_employee(employee_id: int, body: EmployeePatch, username: str = Depends(utils.require_auth)):
    """PARTIAL update - e.g. the middleware sends {"sync_status": "SYNCED"} after a successful delivery."""
    try:
        fields = body.model_dump(mode="json", exclude_unset=True, exclude_none=True)
        employee = utils.patch_employee(employee_id, fields)
        return ApiResponse.success(employee, "Employee updated", username=username)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("PATCH /employees/%s failed", employee_id)
        raise InternalServerError("Could not update the employee") from exc


# ---------------------------------------------------------------- attendance
@att_router.get("")
def get_attendance(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    employee_id: Optional[int] = Query(None, gt=0),
    work_date: Optional[date] = None,
    username: str = Depends(utils.require_auth),
):
    try:
        items, total = utils.list_attendance(limit, offset, employee_id, work_date)
        data = {"items": items, "total": total, "limit": limit, "offset": offset}
        return ApiResponse.success(data, "Attendance retrieved", username=username)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("GET /attendance failed")
        raise InternalServerError("Could not list attendance") from exc


@att_router.post("")
def post_attendance(body: AttendanceCreate, username: str = Depends(utils.require_auth)):
    try:
        return ApiResponse.success(utils.create_attendance(body.model_dump()), "Attendance recorded", 201, username)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("POST /attendance failed")
        raise InternalServerError("Could not record attendance") from exc


@att_router.get("/export.csv")
def export_attendance(username: str = Depends(utils.require_auth)):
    """Whole attendance table as CSV - the file source for the middleware batch scenario."""
    try:
        return Response(
            content=utils.build_attendance_csv(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=attendance.csv"},
        )
    except AppError:
        raise
    except Exception as exc:
        logger.exception("GET /attendance/export.csv failed")
        raise InternalServerError("Could not export attendance") from exc


class AttendanceSyncResult(BaseModel):
    source_version: int = Field(gt=0, le=9223372036854775807)
    success: bool

@att_router.get("/pending.csv")
def pending_attendance(limit: int = Query(50, ge=1, le=1000), attendance_id: Optional[int] = Query(None, gt=0, le=9999999999), username: str = Depends(utils.require_auth)):
    content, total, pending = utils.build_pending_attendance_csv(limit, attendance_id)
    return Response(content=content, media_type="text/csv", headers={"X-Total-Count":str(total),"X-Pending-Count":str(pending),"Cache-Control":"no-store"})

@att_router.post("/{attendance_id}/sync-result")
def acknowledge_attendance(attendance_id: int, body: AttendanceSyncResult, username: str = Depends(utils.require_auth)):
    return utils.attendance_sync_result(attendance_id, body.source_version, body.success)


app.include_router(auth_router)
app.include_router(dept_router)
app.include_router(emp_router)
app.include_router(att_router)

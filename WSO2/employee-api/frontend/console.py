"""Local-only evaluation UI. Proxies HTTP; never performs integration orchestration."""
import csv
import io
import json
import re
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, Header, HTTPException, Path as ApiPath, Query
from fastapi.responses import FileResponse, JSONResponse

app = FastAPI(title="Integration Evaluation Console", version="0.1")
BASE = Path(__file__).resolve().parent


def base(service):
    defaults = {"source": "http://127.0.0.1:8000", "target": "http://127.0.0.1:9083", "camel": "http://127.0.0.1:8080"}
    return os.getenv(f"LAB_{service.upper()}_URL", defaults[service]).rstrip("/")


def request(service, method, path, **kwargs):
    try:
        with httpx.Client(timeout=5 if method == "GET" else (610 if service == "camel" else 15), trust_env=False, follow_redirects=False) as client:
            return client.request(method, base(service) + path, **kwargs)
    except httpx.RequestError:
        raise HTTPException(503, f"{service} unavailable or request timed out. Check runtime and logs before retrying.")


def token_headers(service):
    default_id, default_secret = (("mweval", "secret") if service == "source" else ("lab-destination", "lab-destination-secret"))
    prefix = f"LAB_{service.upper()}_CLIENT_"
    r = request(service, "POST", "/oauth/token", data={"grant_type": "client_credentials", "client_id": os.getenv(prefix + "ID", default_id), "client_secret": os.getenv(prefix + "SECRET", default_secret)})
    if r.status_code != 200:
        raise HTTPException(502, f"{service} token acquisition failed (HTTP {r.status_code})")
    try:
        token = r.json()["access_token"]
        if not isinstance(token, str) or not token:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise HTTPException(502, f"{service} token response invalid")
    headers = {"Authorization": "Bearer " + token}
    if service == "source":
        headers["X-Username"] = "middleware-evaluator"
    return headers


def response(service, method, path, authenticated=False, **kwargs):
    start = time.perf_counter()
    if authenticated:
        kwargs["headers"] = token_headers(service)
    r = request(service, method, path, **kwargs)
    try:
        body = r.json()
    except ValueError:
        body = r.text[:20000]
    # Redact token-like response keys if a future middleware response includes them.
    def redact(x):
        if isinstance(x, dict):
            return {k: ("[redacted]" if k.lower() in {"access_token", "refresh_token", "client_secret", "authorization", "password"} else redact(v)) for k, v in x.items()}
        if isinstance(x, list):
            return [redact(v) for v in x]
        return x
    return JSONResponse({"service": service, "method": method, "path": path, "http_status": r.status_code, "elapsed_ms": round((time.perf_counter()-start)*1000), "body": redact(body)}, status_code=r.status_code if 200 <= r.status_code < 300 and r.status_code not in (204,205) or 400 <= r.status_code <= 599 else 502)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(BASE / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/ui/health/{service}")
def health(service: str):
    if service not in ("source", "target", "camel"):
        raise HTTPException(404, "Unknown service")
    return response(service, "GET", "/health")


@app.get("/ui/employees")
def employees(status: str = Query("PENDING", pattern="^(PENDING|SYNCED|FAILED|ALL)$"), offset: int = Query(0, ge=0)):
    path = f"/employees?limit=20&offset={offset}" + ("" if status == "ALL" else "&sync_status=" + status)
    return response("source", "GET", path, True)


@app.get("/ui/employees/{employee_id}")
def employee(employee_id: int = ApiPath(gt=0)):
    return response("source", "GET", f"/employees/{employee_id}", True)


def batch_limit():
    # Use the same on-disk setting as Camel instead of a second hardcoded limit.
    properties = BASE.parent / "integrations" / "camel" / "application.properties"
    configured = "50"
    for line in properties.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("batch.limit="):
            configured = line.split("=", 1)[1].strip()
    limit = int(configured)
    if not 1 <= limit <= 500:
        raise HTTPException(500, "Invalid batch.limit in application.properties")
    return limit


@app.get("/ui/attendance")
def attendance():
    start = time.perf_counter()
    limit = batch_limit()
    r = request("source", "GET", f"/attendance/pending.csv?limit={limit}", headers=token_headers("source"))
    if r.status_code != 200:
        raise HTTPException(502, f"Source CSV request failed (HTTP {r.status_code})")
    if "text/csv" not in r.headers.get("Content-Type", "").lower():
        raise HTTPException(502, "Source did not return CSV")
    # Preview only: parsing here is for display, not the integration itself.
    reader = csv.reader(io.StringIO(r.text))
    columns = next(reader, [])
    rows = list(reader)
    return {"service":"source", "method":"GET", "path":"/attendance/pending.csv", "http_status":200, "elapsed_ms":round((time.perf_counter()-start)*1000), "columns":columns, "rows":rows[:8], "total":len(rows), "source_total":int(r.headers["X-Total-Count"]), "pending":int(r.headers["X-Pending-Count"]), "unchanged":int(r.headers["X-Total-Count"])-int(r.headers["X-Pending-Count"])}


@app.get("/ui/target/{kind}")
def target(kind: str):
    if kind not in ("employees", "attendance"):
        raise HTTPException(404, "Unknown record type")
    return response("target", "GET", f"/registry/{kind}", True)


@app.get("/ui/target/employees/{employee_id}")
def target_employee(employee_id: int = ApiPath(gt=0)):
    return response("target", "GET", f"/registry/employees/{employee_id}", True)


def check_local_action(lab_request):
    if lab_request != "console":
        raise HTTPException(403, "Expected local console request")


@app.post("/ui/camel/employees/{employee_id}/sync")
def sync(employee_id: int = ApiPath(gt=0), x_lab_request: str = Header(default="")):
    check_local_action(x_lab_request)
    return response("camel", "POST", f"/integrations/employees/{employee_id}/sync", json={})


@app.post("/ui/camel/attendance/run")
def batch(x_lab_request: str = Header(default=""), recovery_id: int | None = Query(None, gt=0, le=9999999999)):
    check_local_action(x_lab_request)
    headers = {"X-Lab-Recovery-Id": str(recovery_id)} if recovery_id is not None else {}
    return response("camel", "POST", "/integrations/attendance/run", json={}, headers=headers)


# Payload evidence is written by Camel, never reconstructed by the console.
EVIDENCE = Path(os.getenv("LAB_EVIDENCE_DIR", str(BASE.parent / "integrations" / "camel" / "evidence"))).resolve()
RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")

def evidence_text(filename, limit=262144):
    root = EVIDENCE / "payloads"
    path = root / filename
    if not path.is_file() or path.is_symlink():
        return None
    with path.open("r", encoding="utf-8", newline="") as f:
        value = f.read(limit + 1)
    if len(value) > limit:
        raise HTTPException(413, "Evidence exceeds the local display limit")
    return value


def csv_excerpt(filename):
    path = EVIDENCE / "payloads" / filename
    if not path.is_file() or path.is_symlink():
        return None
    # Keep exact source CSV text, header plus up to 3 physical data lines.
    # The existing synthetic attendance schema has no multiline fields.
    with path.open("r", encoding="utf-8", newline="") as f:
        return "".join(f.readline(8192) for _ in range(4))


@app.get("/ui/evidence/batch/latest")
def latest_batch_evidence():
    # Only completed report files qualify; ignore older runs without captures.
    reports = sorted(EVIDENCE.glob("attendance-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in reports:
        run_id = path.stem[len("attendance-"):]
        if RUN_ID.fullmatch(run_id) and (EVIDENCE / "payloads" / f"batch-{run_id}-source.csv").is_file():
            return payload_evidence("batch", run_id)
    raise HTTPException(404, "No captured batch runs yet. Execute the updated Camel routes first.")


@app.get("/ui/evidence/{kind}/{run_id}")
def payload_evidence(kind: str, run_id: str):
    if kind not in {"employee", "batch"} or not RUN_ID.fullmatch(run_id):
        raise HTTPException(404, "Unknown evidence run")
    prefix = f"{kind}-{run_id}"
    if kind == "employee":
        data = {"run_id": run_id, "source_json": evidence_text(prefix + "-source.json"),
                "outbound_xml": evidence_text(prefix + "-outbound.xml"),
                "readback_json": evidence_text(prefix + "-readback.json")}
        if all(data[key] is None for key in ("source_json", "outbound_xml", "readback_json")):
            raise HTTPException(404, "No payload captures for this run")
        return data
    source = csv_excerpt(prefix + "-source.csv")
    rows = []
    for index in range(3):
        stem = f"{prefix}-row-{index}"
        outbound = evidence_text(stem + "-outbound.json")
        if outbound is None:
            continue
        ack_status, ack = None, None
        for status in (200, 201):
            ack = evidence_text(f"{stem}-ack-{status}.json")
            if ack is not None:
                ack_status = status
                break
        try:
            attendance_id = int(json.loads(outbound)["attendance_id"])
        except (ValueError, TypeError, KeyError):
            attendance_id = None
        rows.append({"index": index, "attendance_id": attendance_id, "outbound_json": outbound,
                     "ack_http_status": ack_status, "acknowledgement": ack})
    if source is None and not rows:
        raise HTTPException(404, "No payload captures for this run")
    summary = None
    report = EVIDENCE / f"attendance-{run_id}.json"
    if report.is_file() and not report.is_symlink():
        try:
            with report.open(encoding="utf-8") as f:
                summary = json.load(f).get("summary")
        except (OSError, ValueError):
            pass  # report may not yet exist or be fully written
    return {"run_id": run_id, "source_csv": source, "samples": rows, "summary": summary}


@app.get("/ui/target/attendance/{attendance_id}")
def target_attendance_record(attendance_id: int = ApiPath(gt=0)):
    return response("target", "GET", f"/registry/attendance/{attendance_id}", True)


@app.get("/ui/logs")
def integration_logs(limit: int = Query(200, ge=1, le=500), run_id: str | None = Query(None, max_length=128)):
    """Read Camel-owned, atomically written operational events. Local synthetic data only."""
    root = EVIDENCE / "events"
    events = []
    paths = sorted((f for f in root.glob("*.json") if not f.is_symlink()), key=lambda f: f.stat().st_mtime_ns, reverse=True)
    for path in paths:
        try:
            if path.stat().st_size > 8192:
                continue
            event = json.loads(path.read_text(encoding="utf-8"))
            if run_id is not None and event.get("run_id") != run_id:
                continue
            allowed = {k: event.get(k) for k in ("run_id", "kind", "record_id", "stage", "status", "http_status", "attempt")}
            allowed["time"] = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
            events.append(allowed)
            if len(events) >= limit:
                break
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return {"events": events, "limit": limit}

# POC04 change management

See [CHANGE_MANAGEMENT.md](CHANGE_MANAGEMENT.md) for the two implemented changes and before/after demonstration. Start the existing Windows launcher as described in DEMO_GUIDE.md.

> Current operational demo: see `DEMO_GUIDE.md` in the project root. Use `start-demo.cmd` for the seeded demonstration. The older instructions below are historical; do not reset the existing database.

# Employee API (fake source system for the middleware evaluation)

FastAPI + PostgreSQL. Synthetic data only. It is the **source** system; the middleware (Camel / WSO2) reads
employees with `sync_status=PENDING`, transforms JSON to XML, pushes to the WireMock target, then PATCHes
`sync_status` to SYNCED or FAILED.

## Files
| File | Job |
|---|---|
| `init.sql` | 3 tables: departments, employees, attendance_logs (constraints = the 409/400 rules) |
| `schema.py` | request models, error classes (400/401/404/409/500), `ApiResponse` envelope |
| `utils.py` | all functions: DB access, auth/token, error translation |
| `main.py` | routers + global error handlers |
| `seed.py` | 6 departments, 200 employees, 1200 attendance rows, batch CSV with 24 bad rows |
| `tests/` | 50 tests (pytest), run on a separate `hr_test` database |

## Start (Windows PowerShell)
```powershell
cd employee-api
python -m venv .venv ; .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
docker network create mweval          # ignore "already exists"
docker compose up -d employee-db
python seed.py --reset
uvicorn main:app --reload --port 8000
```
Swagger UI: http://localhost:8000/docs

If activation is blocked: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`.

## Every call needs
1. `Authorization: Bearer <token>` from `POST /oauth/token` (form: grant_type=client_credentials, client_id=mweval, client_secret=secret)
2. `X-Username: <name>`  (your "username on every API" rule)

```powershell
$t = (Invoke-RestMethod -Method Post http://localhost:8000/oauth/token -Body @{grant_type='client_credentials';client_id='mweval';client_secret='secret'}).access_token
$h = @{Authorization="Bearer $t"; 'X-Username'='kirtiraj'}
Invoke-RestMethod "http://localhost:8000/employees?sync_status=PENDING&limit=5" -Headers $h
```

## Status codes
200 ok, 201 created, 400 bad input / unknown FK, 401 missing/expired token, 404 not found,
409 duplicate (email, department name, one attendance per employee per day, identical login/logout), 500 our fault (no internals leaked).

## Endpoints
GET /health, POST /oauth/token, GET+POST /departments, GET+POST /employees, GET/PUT/PATCH /employees/{id},
GET+POST /attendance, GET /attendance/export.csv

## Run tests
`docker compose up -d employee-db` then `python -m pytest -q`

## What is verified
Tested on PostgreSQL 16 (sandbox): schema, seed, all endpoints, 50/50 tests.
NOT yet verified: the `docker compose` image build of `employee-api` on your machine (run the API with uvicorn as above first).

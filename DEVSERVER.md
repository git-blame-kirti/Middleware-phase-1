# Dev-server benchmark guide: Camel vs WSO2 vs direct API

Read this file to run the three-way comparison on a Linux dev server. `README.md` covers the original Windows laptop demo. Everything is synthetic: mock source and destination APIs, fake data (`@mockcorp.example`), and lab-only credentials.

```
Camel/employee-api/   Apache Camel 4.22.0 routes + source API + destination API + Camel console
WSO2/employee-api/    WSO2 Micro Integrator 4.5.0 (Docker Compose) + its own copy of source/destination + WSO2 console
TestData/             150 employees, the ORIGINAL 1,200 attendance records, and a SQL loader for both
```

Both stacks use the **same source API and destination API code**. Only the middleware in between differs. Runtime output (evidence/run logs, destination SQLite, `.env*` secrets, `.camel-jbang/`, build output) is git-ignored and regenerated on first run.

---

## 1. Ports

| Component | Camel stack | WSO2 stack |
|---|---|---|
| Source API (FastAPI + PostgreSQL) | 8000 | 8001 |
| Destination API (FastAPI + SQLite) | 9083 | 9084 |
| Middleware runtime | 8080 (Camel) | 8290 (WSO2 MI) |
| Console UI | 5173 | 5174 |
| PostgreSQL | 5433 (container `employee-db`) | internal Docker network only |
| Mailpit SMTP / web UI (failure alerts) | 1025 / 8025 | internal / 8026 |

The ports don't overlap, so both stacks can be installed side by side. Benchmark them one at a time.

**Camel stack host ports are configurable** (compose reads them from the shell or a `.env` file next to `docker-compose.yml`): `SOURCE_API_PORT` (default 8000, e.g. `SOURCE_API_PORT=8010`), `DB_PORT` (5433), `CAMEL_PORT` (8080). PostgreSQL is published on **127.0.0.1 only** by default (`DB_BIND=127.0.0.1`); the source API still listens on all interfaces unless you set `SOURCE_API_BIND=127.0.0.1`. The ports used *inside* Docker (`employee-db:5432`, `employee-api:8000`) never change. If you change the source port, point Camel and the console at it with `LAB_SOURCE_URL` (next section).

## 2. Environment variables

### Camel stack (all have working lab defaults)

| Used by | Variable | Default |
|---|---|---|
| Source API | `DATABASE_URL` | `postgresql+psycopg2://hr_user:hr_pass@localhost:5433/hr_db` |
| Source API | `CLIENT_ID` / `CLIENT_SECRET` | `mweval` / `secret` |
| Source API | `JWT_SECRET`, `TOKEN_TTL_SECONDS` | dev-only key, `600` |
| Destination API | `LAB_TARGET_CLIENT_ID` / `LAB_TARGET_CLIENT_SECRET` | `lab-destination` / `lab-destination-secret` |
| Destination API | `LAB_TARGET_JWT_SECRET`, `LAB_TARGET_DB` | dev-only key, `destination/state/destination.sqlite3` |
| Destination (fault wrapper only) | `LAB_SEEDED_INCIDENTS` | `[]` = no faults |
| **Camel (must be set)** | `LAB_SOURCE_CLIENT_ID` / `LAB_SOURCE_CLIENT_SECRET` | `mweval` / `secret` |
| **Camel (must be set)** | `LAB_TARGET_CLIENT_ID` / `LAB_TARGET_CLIENT_SECRET` | `lab-destination` / `lab-destination-secret` |
| Camel, optional | `LAB_SOURCE_URL`, `LAB_TARGET_URL` | `http://127.0.0.1:8000`, `http://127.0.0.1:9083` |
| Camel, optional | `LAB_SMTP_HOST`, `LAB_SMTP_PORT` | `127.0.0.1`, `1025` |
| Camel console | `LAB_SOURCE_URL`, `LAB_TARGET_URL`, `LAB_CAMEL_URL` | `http://127.0.0.1:8000`, `:9083`, `:8080` |
| Docker Compose (host side) | `SOURCE_API_PORT`, `SOURCE_API_BIND`, `DB_PORT`, `DB_BIND`, `CAMEL_PORT` | `8000`, `0.0.0.0`, `5433`, `127.0.0.1`, `8080` |

Camel settings such as batch size (**150**), token cache lifetime (`token.cache.seconds`, 570), retry timing and SMTP are in `Camel/employee-api/integrations/camel/application.properties`. `LAB_SOURCE_URL` and `LAB_TARGET_URL` override the API addresses there, so a changed source port needs no file edit.

### WSO2 stack

`python integrations/wso2/setup.py` (run automatically by `wso2_launcher.py start`) generates `WSO2/employee-api/.env.wso2` with random values. Don't share that file. It contains:

`WSO2_DB_PASSWORD`, `WSO2_SOURCE_CLIENT_ID`/`_SECRET`, `WSO2_TARGET_CLIENT_ID`/`_SECRET`, `WSO2_SOURCE_JWT_SECRET`, `WSO2_TARGET_JWT_SECRET`, `WSO2_CONTROL_KEY`, `WSO2_HOST_UID`, `WSO2_SHARED_GID`.

Every call to the MI integration API needs the header `X-Lab-Key: <WSO2_CONTROL_KEY>`.

## 3. Prerequisites

* Docker with Compose v2, and Python 3.12
* Camel only: **either** run it in Docker (section 5, no Java needed) **or** install Java 21 plus the Camel JBang CLI (`camel`), tested with Camel **4.22.0**. Add `--camel-version=4.22.0` to `camel run` if your CLI resolves another version. The first run downloads from Maven Central.
* WSO2 only needs Docker and Python. MI and the JDK are built inside the image.

## 4. Test data (`TestData/`)

| File | What it is |
|---|---|
| `employees_150.csv` / `.json` | The 150 employee records (IDs 1–150) the employee sync test runs over |
| `attendance_1200_original.csv` | **The original 1,200 attendance records** from the laptop, copied byte-for-byte from Camel's captured source extract (SHA-256 `3fc67bb7…c43529`). 60 employees × 20 weekdays, dated 27 Oct – 23 Nov 2026. |
| `seed_benchmark.sql` | Loads exactly those 150 employees (all PENDING) plus the original 1,200 attendance rows (all pending) into an **empty** source database. It refuses to run on a non-empty one. This was tested on PostgreSQL 16 against this code's `init.sql`. |

**Recommended:** load `seed_benchmark.sql` into both stacks so they start from identical data (steps below). The built-in `seed.py` cannot do this. It generates 200 employees by default, dates attendance relative to the day you run it, and Camel's copy marks the first 10 employees as already SYNCED (see Known issues).

## 5. Run steps

### Camel stack, Linux (Windows equivalents in `Camel/employee-api/start.md`)

```bash
cd Camel/employee-api
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
docker network create mweval 2>/dev/null || true
docker compose up -d employee-db                 # PostgreSQL 16 on 127.0.0.1:5433; init.sql creates the schema
docker exec -i employee-db psql -U hr_user -d hr_db -v ON_ERROR_STOP=1 < ../../TestData/seed_benchmark.sql
docker run -d --name middleware-mailpit -p 127.0.0.1:1025:1025 -p 127.0.0.1:8025:8025 axllent/mailpit   # optional, failure e-mails
```

Then start each service in its own terminal (venv active, from `Camel/employee-api`). `SRC_PORT` is the source API port. Use `8000`, or another free port such as `8010`; if you run the source API as a container instead, set `SOURCE_API_PORT` to the same value:

```bash
export SRC_PORT=8000
python -m uvicorn main:app --host 127.0.0.1 --port $SRC_PORT                  # source API
python -m uvicorn destination.target_api:app --host 127.0.0.1 --port 9083     # destination, no faults
```

**Camel option A, in Docker (no Java on the server).** Linux only. The container uses host networking, so it reaches the source API, the destination API and Mailpit on `127.0.0.1` exactly like the native run. Camel's token cache, v2 contract and batch size 150 are the defaults. The container runs Camel as a non-root user and, at start-up, makes `integrations/camel/evidence` writable for it, so it works whoever owns that host folder; it refuses to start with a clear message if the folder can't be made writable.

```bash
SOURCE_API_PORT=$SRC_PORT docker compose --profile camel up -d --build camel
docker compose logs -f camel                     # first start downloads Camel jars, allow a few minutes
ls integrations/camel/evidence/events | head -3   # evidence appears here after the first sync (the container fixes the folder's permissions itself)
```

**Camel option B, native** (Java 21 + `camel` CLI):

```bash
cd integrations/camel && \
LAB_SOURCE_URL=http://127.0.0.1:$SRC_PORT \
LAB_SOURCE_CLIENT_ID=mweval LAB_SOURCE_CLIENT_SECRET=secret \
LAB_TARGET_CLIENT_ID=lab-destination LAB_TARGET_CLIENT_SECRET=lab-destination-secret \
camel run integration.camel.yaml attendance-batch.camel.yaml --profile=prod --port=8080
```

Optional console (it follows `LAB_SOURCE_URL` too):

```bash
LAB_SOURCE_URL=http://127.0.0.1:$SRC_PORT python -m uvicorn frontend.console:app --host 127.0.0.1 --port 5173
```

Health: `curl 127.0.0.1:$SRC_PORT/health`, `:9083/health`, `:8080/health`.

### WSO2 stack (Linux or Windows)

```bash
cd WSO2/employee-api
python3 integrations/wso2/setup.py                                         # creates .env.wso2
docker compose --env-file .env.wso2 -f docker-compose.wso2.yml up -d --wait wso2-db
docker compose --env-file .env.wso2 -f docker-compose.wso2.yml exec -T wso2-db \
  psql -U wso2_hr -d wso2_hr -v ON_ERROR_STOP=1 < ../../TestData/seed_benchmark.sql
python3 wso2_launcher.py start                                             # builds images, starts everything
```

The launcher's seed step sees the existing 150 employees and leaves them alone. If you skip the SQL load, it seeds 200 employees itself. Health: `curl 127.0.0.1:8290/wso2/health`. Console: `http://127.0.0.1:5174`. Other commands: `python3 wso2_launcher.py status | logs | stop`.

## 6. Endpoints to drive the test

| Flow | Camel | WSO2 |
|---|---|---|
| Sync one employee | `POST http://127.0.0.1:8080/integrations/employees/{id}/sync` | `POST http://127.0.0.1:8290/wso2/employees/{id}/sync` + `X-Lab-Key` |
| Attendance batch (one page) | `POST http://127.0.0.1:8080/integrations/attendance/run` | `POST http://127.0.0.1:8290/wso2/attendance/run` + `X-Lab-Key` |

Employee sync handles **one employee per call** (IDs 1–150). The attendance batch handles **attendance rows**, not employees: up to the configured batch size per call, out of 1,200.

**What one employee sync does.** A direct-API baseline should do the same steps:
1. `POST {source}/oauth/token` (form: `grant_type=client_credentials`, `client_id`, `client_secret`) to get a token
2. `GET {source}/employees/{id}` with `Authorization: Bearer …` and `X-Username: <2–50 chars>`
3. Map JSON → XML `<EmployeeRecord>` (EmployeeId, FullName, Email, Department, Designation, Status; v2 adds `EmployeeCode` = `EMP-{id}`) and validate it against `employee.xsd`
4. `POST {target}/oauth/token`, then `POST {target}/registry/employees` (`Content-Type: application/xml`)
5. `GET {target}/registry/employees/{id}` and compare the fields
6. `PATCH {source}/employees/{id}` with `{"sync_status":"SYNCED"}`

API docs: source `/docs`, destination `/docs`. For reconciliation, use source `GET /employees?sync_status=SYNCED&limit=500` (`data.total`) and destination `GET /registry/employees` (`total` and `employee_ids`).

**Reset between runs** (empty destination, all 150 employees and 1,200 attendance rows pending again):
* **Camel:** stop the services. Delete `Camel/employee-api/destination/state/destination.sqlite3`. Run `docker compose down -v` in `Camel/employee-api`, which removes the `employee_pgdata` volume. Then repeat the `up` and SQL-load steps from section 5.
* **WSO2:** run `python3 wso2_launcher.py stop`, then `docker compose --env-file .env.wso2 -f docker-compose.wso2.yml down -v`. Delete `integrations/wso2/state/destination.sqlite3`, then repeat the SQL-load and `start` steps from section 5.

## 7. Known issues (as shipped)

1. **Both stacks now run the same settings:** employee contract **v2** (7 fields, `EmployeeCode`), attendance **batch size 150**, and cached OAuth tokens. Camel ships that way. WSO2 needs v2 selected in its console's release management if it is not already. Camel's change-management tool (`change_management/`) can still switch Camel back to v1/50, but its "updated" profile is v2/150 now. Check `integrations/camel/application.properties` (`batch.limit=150`) before a timed run.
2. **WSO2 injects faults by default.** `docker-compose.wso2.yml` hard-codes failures on employees 12–15 (503 ×2, 401, 422, 503 ×3) and attendance 2–5, for the error-handling demo. For clean timings, create `docker-compose.nofault.yml` containing `services: {wso2-target: {environment: {LAB_SEEDED_INCIDENTS: '[]'}}}` and add `-f docker-compose.nofault.yml` to the compose commands. Note that `wso2_launcher.py` always uses the base file.
3. **Camel's `start-demo.cmd` / `demo_launcher.py` are Windows-only demo launchers.** They inject faults on the first 5 pending IDs and expect the laptop's existing `employee-db` container. Use the manual steps above on the server.
4. **Token caching (matches WSO2).** Camel keeps the source and destination tokens in memory and reuses each until `token.cache.seconds` (570 s, i.e. the 600 s token lifetime minus 30 s, as in WSO2). A 401 forces one refresh and replay. The cache is lost on a Camel restart, and Camel's own token calls are no longer visible per employee in the evidence events (only the refreshes are). The direct-API baseline should cache tokens the same way for a fair comparison.
5. **Seeding differences.** Camel's `seed.py` marks employees 1–10 as SYNCED and has no `--all-pending` option. WSO2's auto-seed creates 200 employees, all PENDING. Use `seed_benchmark.sql` for identical data.
6. **Source API limit differs.** Camel's copy of `main.py` caps `/attendance/pending.csv` at 500 rows per request and WSO2's caps it at 1,000. Camel's console also rejects a batch size above 500.
7. **Test status.** The Camel tests that don't need PostgreSQL pass (27 passed, 1 skipped), as do all WSO2 tests (48 Python + 24 JavaScript). The Camel container has since been started on the dev server, which exposed an evidence-folder permission bug that is now fixed in `docker-entrypoint.sh` (see `RELEASE_NOTES.md`). The fix was tested here at the file-permission level with a stand-in for Camel (owner uid 1234, root-owned, pre-existing sub-folders, read-only), but not in a rebuilt image. **Re-check after pulling:** `docker compose --profile camel up -d --build camel`, sync one employee, confirm files appear in `integrations/camel/evidence/events`, and that a second sync makes no `/oauth/token` call.
8. **The WSO2 folder contains an older copy of the Camel files** (`integrations/camel/`, `start-camel.cmd`, `start-demo.cmd`, `change_management/`). It is still v2 / batch 100 and has no token cache. WSO2's tests and contract generator read the XSDs from there, so it is kept. **Run Camel only from `Camel/employee-api`.**
9. **Generic Docker names in the Camel compose file.** `Camel/employee-api/docker-compose.yml` uses the container names `employee-db`, `employee-api` and `camel-runtime`, and the volumes `employee_pgdata` and `camel_m2`. Check that the server has none of those. PostgreSQL is now published on 127.0.0.1 only. The source API port still listens on all interfaces by default (set `SOURCE_API_BIND=127.0.0.1` to restrict it). The WSO2 services publish on 127.0.0.1 only.
10. **`batch/in/employees_batch.csv` (300 rows, 24 deliberately invalid) is validation data from the 200-employee seed.** It is not benchmark input, and its 4 "duplicate email" rows point at employees above 150. No integration flow reads it.
11. **Lab-only security.** Static demo credentials on the Camel stack, no TLS, and no inbound auth on Camel's endpoints. Keep everything on the dev server or a private network.

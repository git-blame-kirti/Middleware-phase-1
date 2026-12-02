# Middleware Phase 1

This repository contains two local implementations of the synthetic employee integration evaluation:

- [`Camel/employee-api`](Camel/employee-api/) — FastAPI source and destination mocks, Apache Camel routes, and the Camel console.
- [`WSO2/employee-api`](WSO2/employee-api/) — the same source/destination scenario integrated with WSO2 Micro Integrator and a separate console.

The two implementations keep their source data and runtime state separate. This is an evaluation/demo project, not a production deployment.

> **Dev-server benchmark (Camel vs WSO2 vs direct API):** see [`DEVSERVER.md`](DEVSERVER.md) for Linux run steps, ports, env vars, the shared test data in [`TestData/`](TestData/) (150 employees + the original 1,200 attendance records), and known issues that affect the comparison.

## Requirements

- Windows with PowerShell and Docker Desktop using Linux containers.
- Python 3.12 or a compatible version supported by the project dependencies.
- For Camel: Apache Camel CLI (`camel` available on `PATH`) and its Java/JBang runtime.
- For WSO2: Docker Compose v2; host Maven and Java are not required for the packaged Docker startup.

## Start the WSO2 edition

From the repository root in PowerShell:

```powershell
cd .\WSO2\employee-api
.\start-wso2.cmd
```

The first start creates a local `.env.wso2`, builds/downloads the required images, and starts the isolated database and services. It can take several minutes and needs internet access. Open the console at <http://localhost:5174>.

Useful commands from `WSO2\employee-api`:

```powershell
python wso2_launcher.py status
python wso2_launcher.py logs
python wso2_launcher.py stop
```

Stopping preserves the database and evidence. Do not use `docker compose down -v` unless you intend to delete the WSO2 database volume.

## Start the Camel edition

The Windows demo launcher expects Docker Desktop, the Apache Camel CLI, installed Python dependencies, and an initialized `employee-db` container. For a new local demo database, run from the repository root:

```powershell
cd .\Camel\employee-api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
docker network create mweval
docker compose up -d employee-db
python seed.py --reset
.\start-demo.cmd
```

If `mweval` already exists, Docker will report that; keep using the existing network. `seed.py --reset` clears and recreates the source demo data, so use it only with a fresh/disposable local database. The launcher checks for the incremental attendance schema and does not reset existing data. If that schema is missing on an existing database, apply `delta.sql` as described in [`DEMO_GUIDE.md`](Camel/employee-api/DEMO_GUIDE.md) before starting.

Open the Camel console at <http://localhost:5173>. `start-demo.cmd` starts the local source API, destination mock, Camel routes, console, and Mailpit when prerequisites are ready.

## Local ports

| Camel service | Host port |
|---|---:|
| Employee source API / docs | 8000 |
| PostgreSQL | 5433 |
| Destination mock API | 9083 |
| Camel integration API | 8080 |
| Camel console | 5173 |
| Mailpit web / SMTP | 8025 / 1025 |

| WSO2 service | Host port |
|---|---:|
| WSO2 console | 5174 |
| WSO2 Micro Integrator API | 8290 |
| Isolated source API / docs | 8001 |
| Isolated destination API / docs | 9084 |
| Mailpit web UI | 8026 |
| PostgreSQL | Internal Docker network only |

Published services are intended for local access. Check for port conflicts if a launcher reports that a port is already in use.

## Environment variables

### Camel

`Camel/employee-api/.env.example` documents the source API defaults. The application reads environment variables directly; the example file is not loaded automatically.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Source PostgreSQL connection; default `postgresql+psycopg2://hr_user:hr_pass@localhost:5433/hr_db` |
| `JWT_SECRET` | Source API token signing key |
| `TOKEN_TTL_SECONDS` | Source API token lifetime; default `600` |
| `CLIENT_ID`, `CLIENT_SECRET` | Source API OAuth client credentials |
| `LAB_SOURCE_CLIENT_ID`, `LAB_SOURCE_CLIENT_SECRET` | Source credentials used by Camel and the console |
| `LAB_TARGET_CLIENT_ID`, `LAB_TARGET_CLIENT_SECRET` | Destination credentials used by Camel and the console |
| `LAB_SOURCE_URL`, `LAB_TARGET_URL`, `LAB_CAMEL_URL` | Optional console service URL overrides |
| `LAB_EVIDENCE_DIR` | Optional console evidence directory override |

The launch scripts provide synthetic demo defaults for the `LAB_*` credentials. Override them in the current PowerShell session if needed. Do not use real or corporate credentials.

### WSO2

`start-wso2.cmd` creates `.env.wso2` on first launch using `integrations/wso2/setup.py`. It contains generated local secrets and should not be shared or committed. The generated variables are `WSO2_HOST_UID`, `WSO2_SHARED_GID`, `WSO2_DB_PASSWORD`, `WSO2_SOURCE_CLIENT_ID`, `WSO2_SOURCE_CLIENT_SECRET`, `WSO2_TARGET_CLIENT_ID`, `WSO2_TARGET_CLIENT_SECRET`, `WSO2_SOURCE_JWT_SECRET`, `WSO2_TARGET_JWT_SECRET`, and `WSO2_CONTROL_KEY`.

## Tests and detailed docs

- Camel: from `Camel\employee-api`, start `employee-db`, then run `python -m pytest -q`.
- WSO2 regression tests and live verification commands are documented in [`WSO2/employee-api/integrations/wso2/README.md`](WSO2/employee-api/integrations/wso2/README.md).
- See each project's `DEMO_GUIDE.md` and integration README for workflow details, troubleshooting, and evidence.

## Known issues and limitations

- Both editions use synthetic local services and demo credentials. The consoles are not production authentication/authorization portals; keep the services bound to localhost.
- Camel's `start-demo.cmd` does not provision or reset the source PostgreSQL container. It expects `employee-db` to exist and the incremental schema to be present. The reset seed command is destructive to that local database.
- WSO2 scheduling is disabled on each MI startup; attendance batches are manual until explicitly enabled in the console.
- The WSO2 edition is a single-runtime local implementation. It has no high-availability/distributed coordination, production identity integration, managed secrets, or production-grade shared evidence storage. Its custom Java transport/operations mediators also need maintenance.
- The seeded HTTP 401/422/503 incidents are deterministic demo fixtures, not live upstream failures. Their exact outcomes can differ after incidents are consumed or source records are acknowledged.
- First WSO2 startup needs Docker image/dependency downloads. Validate Docker Desktop and the Windows launcher on the target machine; see the WSO2 verification report for the tested behaviors and environment-specific checks.
- These projects have not been approved for production. TLS, enterprise IAM, multi-replica operation, retention, capacity/load testing, and real enterprise connectors remain outside scope.

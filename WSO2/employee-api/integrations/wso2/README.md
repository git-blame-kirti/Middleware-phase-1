# WSO2 integration evaluation

This package implements all four mandatory POCs using **WSO2 Micro Integrator 4.5.0** and the supplied Camel project's mock API contracts. It adds a separate WSO2 console and separate data. Camel routes, Camel UI, source code and destination business rules are retained.

This is an engineered **local evaluation implementation**, not approval to deploy to production. Actual native MI verification evidence is included under `verification/`. Docker configuration was validated; the Docker stack and Windows launcher still need execution on the destination laptop.

## Start on Windows

1. Extract the complete archive into a **new folder**, for example `C:\middleware-wso2`. Open the inner `employee-api` folder. Do not paste individual WSO2 files over an already running Camel demo.
2. Start **Docker Desktop**, using Linux containers. Python 3.12 (or your existing compatible project Python) must be available as `python`. Maven, a host JDK and JBang are **not required** for the packaged Docker run.
3. Double-click **`start-wso2.cmd`**. It creates random local credentials once, validates Compose, builds the Python/MI images, starts the database and services, seeds only an empty WSO2 database, then waits for readiness.
4. Open **http://localhost:5174**. Source API, MI and destination must all show **UP**.
5. Begin with **Employee API → employee 11 → Sync employee**. Batch execution is manual until you enable scheduling.

First launch downloads images and Python dependencies; allow several minutes and an internet connection. Subsequent launches reuse images and persistent data. The launcher never wipes a database or automatically starts an integration run.

### Terminal equivalent

Run these commands in the **new `employee-api` project root**:

```powershell
python wso2_launcher.py start
```

For diagnostics or shutdown:

```powershell
python wso2_launcher.py status
python wso2_launcher.py logs
python wso2_launcher.py stop
```

Stopping preserves database, destination and evidence data. Do not use `docker compose down -v` unless you intentionally want to delete the isolated source database. The existing Camel `docker-compose.yml` is not used by these commands.

## What runs where

| Component | Host address | Responsibility |
|---|---|---|
| WSO2 console | http://localhost:5174 | Commands, preview, evidence and release management |
| WSO2 MI | http://localhost:8290/wso2/health | Actual integration orchestration |
| WSO2 source | http://localhost:8001/docs | Original source API; isolated PostgreSQL database |
| WSO2 destination | http://localhost:9084/docs | Original destination rules; isolated SQLite database |
| Mailpit | http://localhost:8026 | Captured failure emails; no real recipient |
| PostgreSQL | Internal Docker network only | Source records and version checkpoints |

All published ports bind to `127.0.0.1`. WSO2 transport and management ports other than the integration API are not published. Credentials are generated in `.env.wso2`, excluded from Docker build context and Git, and never sent to the browser. Do not share that file or a raw `docker compose config` output.

## POC 1 — employee API integration

`POST /wso2/employees/{id}/sync`

1. Authenticate the operator's command with a local control key.
2. Acquire a source OAuth2 client-credentials token and fetch the employee JSON.
3. Use the **native Synapse PayloadFactory** to produce XML.
4. Use the **native Validate mediator** with the active v1/v2 XSD.
5. Deliver XML using a destination OAuth2 token.
6. Fetch destination data and compare every mapped business field.
7. Acknowledge the source only after successful comparison.

Exact source JSON, outbound XML and destination readback are written under a unique run ID. Identical delivery returns `ALREADY_APPLIED`. Different business data under the same employee ID returns a conflict, not an overwrite. Failed attempts flag the source employee `FAILED` when the source is reachable.

## POC 2 — incremental attendance batch

`POST /wso2/attendance/run`

The same Synapse sequence is used by the API and a native WSO2 Quartz task. Each extraction selects **up to 50 pending rows**, parses CSV including quoted commas/newlines, validates each row, delivers JSON, verifies readback, then posts the source-version acknowledgement. A bad row does not stop the remaining rows.

Scheduling is disabled **on every MI restart**. Enable it from Attendance batch only when ready. The task checks every 300 seconds; enabling does not promise a new full 300-second delay because the task's existing cadence is retained. Concurrent manual/scheduled commands cannot overlap on the single runtime. Rejected concurrent manual commands return HTTP 409.

Recovery uses `X-Recovery-Id` to request one still-pending source record. It reads current source data instead of blindly replaying an old failed payload. A record already acknowledged yields a successful empty batch.

Source versions prevent an old acknowledgement clearing a newer change. A destination commit followed by a lost source acknowledgement is safe to replay: the destination returns `ALREADY_APPLIED`, and the source checkpoint can then advance.

## POC 3 — failure, duplicate and recovery demonstration

The supplied destination incident middleware is reused. Failures occur only on matching authenticated destination writes; the integration decides whether/how to retry.

| Employee ID | Attendance ID | Incident | Expected first run |
|---:|---:|---|---|
| 11 | 1 | None | Success |
| 12 | 2 | HTTP 503 twice | Third delivery attempt succeeds |
| 13 | 3 | HTTP 401 once | Refresh token once; replay succeeds |
| 14 | 4 | HTTP 422 once | No retry for this business rejection; failure retained |
| 15 | 5 | HTTP 503 three times | Retry budget exhausted; failure retained |

Retry policy: at most **three delivery attempts total**, including any 401 replay. Retry 408, 429, 500, 502, 503, 504 and transport/timeout failures. Do not retry 400, 403, 404, 409 or 422. Tokens have their own bounded three-attempt acquisition policy. Backoff starts at 250 ms, doubles, includes jitter and caps at 2 seconds; numeric `Retry-After` is honored within that cap. Connection timeout is 2 seconds; request timeout is 4 seconds. These are explicit local-demo settings, not production SLOs.

In Runs & recovery, inspect the per-attempt HTTP statuses, payloads and retained failure. Choose **Recover** after the incident has been consumed. A successful recovery removes the record from the current dead-letter list while preserving historical evidence.

Failures create a persistent notification outbox entry. The notifier sends to a **local Mailpit SMTP sink**, with receipt status visible in the console. This demonstrates an actual SMTP handoff. It does not send email to Payal, Arijit, Naren or any real mailbox. If SMTP is unavailable, messages remain queued and are retried. A crash between SMTP delivery and receipt persistence may cause a duplicate notification; Message-ID remains stable.

To replay the predefined incidents later, run `python wso2_launcher.py rearm`. It restarts only the WSO2 destination and resets its process-local incident counters. It preserves destination business records. Already-acknowledged attendance records remain acknowledged, so use employee incidents for repeat demonstrations without resetting source data.

## POC 4 — real integration change and rollback

Use the **Change management** page:

1. **Capture baseline**: requires v1; actually syncs employee 11 and records real v1 payloads plus the deployed sequence hash.
2. **Deploy & verify v2**: drains active work, disables scheduling, atomically replaces the active Synapse contract sequence, waits for MI to load it, syncs employee 11, and verifies `EmployeeCode=EMP-11` in the actual output and destination.
3. **Rollback & verify v1**: restores the six-field mapping, verifies a real v1 sync, and retains the destination's already-added EmployeeCode. Rollback does not erase business data.

The two immutable contract candidates are in `versions/`. The schemas are separate v1/v2 local entries; each candidate selects its matching schema. A release changes one active sequence file. Evidence includes before/after hashes, a diff, elapsed deployment/verification time, baseline reference and actual verification payloads.

If live verification fails, the tool attempts to restore the previous artifact. If restoration cannot be confirmed, the runtime stays drained for operator review. No synthetic baseline is accepted as successful evidence.

**Comparison scope:** Camel's supplied change demo also modifies the batch page limit from 50 to 100. This WSO2 change deliberately keeps the requested 50-record page size and demonstrates the shared employee-contract change. Do not claim that the batch-limit change was timed identically across both platforms.

## Design and maintenance

Integration logic lives in reviewable Synapse XML and the pure mapping/CSV script library. There are no source-to-destination integration calls in the UI. Two generic Java Class mediators add transport and operational support:

- `HttpExchange`: HTTP/OAuth2, bounded retries/timeouts, token refresh, per-attempt evidence.
- `Operations`: command authentication, single-runtime admission, evidence capture, dead-letter state and control status.

This is an intentional extension, not a claim that every capability is zero-code WSO2 configuration. Native PayloadFactory, Validate, filters, sequences, Script mediators and Quartz remain in use. This custom Java component increases maintenance and must count against the productivity comparison.

The prebuilt JAR is included, with source and a reproducible build command. To rebuild using a locally downloaded MI 4.5.0 runtime and JDK 17+:

```powershell
python integrations/wso2/generate.py
python integrations/wso2/build.py --mi-home C:\tools\wso2mi-4.5.0
python wso2_launcher.py start
```

`generate.py` does not overwrite an active v2 contract. Java changes need an MI restart/rebuilt image; Synapse contract changes are hot-deployed through the release workflow. Native deployment is also possible with `build.py --deploy`, after setting all WSO2 environment variables and running the original source/destination services against isolated data.

## Tests and evidence

`python wso2_launcher.py verify` runs non-resetting live acceptance checks against the running Docker stack. It creates synthetic test records, tests escaping, delivery, replay, conflict, recovery and checkpoints, then runs the contract deployment cycle. It ends on v1 with scheduling disabled. Install `requirements.txt` into your host virtual environment first if it does not already contain `httpx`.

For code regression checks:

```powershell
python -m pytest -q integrations/wso2/tests destination/tests change_management/tests frontend/tests --import-mode=importlib
node integrations/wso2/tests/test_flows.js
```

Node is needed only for the standalone script tests, not for Docker startup. See `verification/TEST_REPORT.md` for exactly what was executed during this implementation, including native runtime tests and remaining environment checks.

Evidence is written under `integrations/wso2/evidence/` on your machine:

- `runs/`: complete per-run results; `RUNNING` means incomplete/interrupted until verified.
- `payloads/<run-id>/`: exact integration source/outbound/readback captures.
- `events/`: per-attempt metadata without credentials.
- `dead-letter/`: current failed records; successful recovery clears the corresponding entry.
- `outbox/` and `notifications/`: queued failure notices and SMTP receipts.
- `changes/`: real baseline, release hashes/diffs and verification results.

Payload captures contain synthetic personal fields. Treat them as restricted records if the platform is later connected to real data.

## Troubleshooting

| Symptom | Check/action |
|---|---|
| Docker not reachable | Start Docker Desktop and select Linux containers; run `docker info`. |
| Port already allocated | Check 5174, 8290, 8001, 9084 and 8026; stop the conflicting process or update Compose and launcher URLs consistently. |
| Source DOWN | Inspect `wso2-db`, `wso2-seed` and `wso2-source` logs. Existing source data is never reseeded automatically. |
| MI DOWN | Inspect MI logs for artifact/JAR loading or permissions; first startup can take longer than the Python services. |
| Authentication error | Do not regenerate `.env.wso2` for existing containers. Recreate services with the same environment file after intentional credential changes. |
| HTTP 409 runtime busy | Inspect the active run; wait for completion. A drained runtime can be resumed through `/wso2/control` after reviewing change evidence. |
| Change says baseline missing | Capture a successful v1 baseline before deploying v2. |
| Persistent `.change.lock` after a process crash | Inspect whether a deployment is still running and the MI control status before removing the abandoned lock. |
| Notification QUEUED | Start Mailpit/notifier and inspect logs. Reconciliation queues failed run reports that lack an outbox entry. |
| Linux bind mount permission error | Run setup.py as the project owner. It records host UID/GID; the MI container receives the shared group. Evidence directories use group inheritance. |
| Source pending count differs from 1200 | Prior manual/scheduled test runs have acknowledged records. Use run evidence to explain the difference; no hidden reset occurs. |

## Production evaluation boundary

The assignment explicitly requires mentor review and GCP validation before production selection. The current deployment is a **single-runtime local system**: it has no distributed lease, replicated evidence store, enterprise RBAC, TLS between internal mock services, managed secrets, load testing, retention automation, broker-backed durable work queue or supported production patch policy. Java transport currently blocks an MI worker during I/O/backoff. These are explicit phase-2 engineering items, not silently completed production features.

For production, replace local shared-key control with authenticated roles, use TLS/mTLS and managed secrets, replace local evidence/outbox with durable shared storage, design admission/idempotency for multiple replicas, add metrics/tracing and retention, validate outage/restart behavior under load, and obtain support/licensing review for the selected distribution. Do not describe SOAP, real Oracle Fusion/ServiceNow/Zoho connectors, GCP deployment or load capacity as tested here.

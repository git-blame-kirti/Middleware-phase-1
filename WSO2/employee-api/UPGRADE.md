> Current operational demo: see `DEMO_GUIDE.md` in the project root. Use `start-demo.cmd` for the seeded demonstration. The older instructions below are historical; do not reset the existing database.

# Enterprise Integration Lab — Incremental batch and resilience upgrade

This overlay is based on the uploaded `middleware task -1 (2).zip` inner `employee-api` source, plus the earlier payload-evidence patch. It contains updated source code, not the existing database, virtual environment, or prior run evidence. **Extract over the existing inner project folder, not into a new empty folder if you want to retain your state.** No database reset, reseeding, or deletion of prior evidence is required.

## Installation (Windows PowerShell)

1. Stop Camel, the source API, destination API, and frontend proxy. Keep PostgreSQL running. Back up the project and the two databases before applying changes. Do not overwrite `destination/state/` or `integrations/camel/evidence/`. Retain your actual environment settings; `application.properties` in this overlay contains the original local endpoints and new defaults.
2. Extract this ZIP into `<your-project-folder>\employee-api` and allow replacement of the updated source/configuration files.
3. From that inner folder, apply the additive source migration **before restarting the source API**:

   ```powershell
   Get-Content .\delta.sql -Raw | docker exec -i employee-db psql -v ON_ERROR_STOP=1 -U hr_user -d hr_db
   if ($LASTEXITCODE -ne 0) { throw 'Migration failed; do not start the new routes.' }
   ```

   `delta.sql` is safe to re-run against the same source schema; it does not clear data or reset checkpoints. `init.sql` also includes the migration for future clean installs. Do not run `init.sql` against your existing database. SQLite adds the version column on first API access without replacing stored rows.
4. Start source, destination and frontend in separate PowerShell terminals from the inner folder with your existing virtual environment active:

   ```powershell
   python -m uvicorn main:app --host 127.0.0.1 --port 8000
   # Separate terminal:
   python -m uvicorn destination.target_api:app --host 127.0.0.1 --port 9083
   # Separate terminal:
   python -m uvicorn frontend.console:app --host 127.0.0.1 --port 5173
   ```

   If the source API normally runs in Docker rather than Uvicorn, rebuild/restart only its API container using the existing Compose setup; do not remove the PostgreSQL volume.
5. Start a local SMTP capture inbox (Mailpit; synthetic test messages only):

   ```powershell
   docker run -d --name middleware-mailpit -p 127.0.0.1:1025:1025 -p 127.0.0.1:8025:8025 axllent/mailpit
   # On subsequent starts, if the container already exists:
   # docker start middleware-mailpit
   ```

   View `http://127.0.0.1:8025`. Default recipients are reserved `.example` addresses, not real company addresses. The SMTP alert is sent by Camel's Mail component; SMTP acceptance is not proof of real-world email delivery. Corporate SMTP, approved recipients, TLS/auth and secret management are separate deployment work.
6. Start Camel in another terminal:

   ```powershell
   cd .\integrations\camel
   $env:LAB_SOURCE_CLIENT_ID='mweval'
   $env:LAB_SOURCE_CLIENT_SECRET='secret'
   $env:LAB_TARGET_CLIENT_ID='lab-destination'
   $env:LAB_TARGET_CLIENT_SECRET='lab-destination-secret'
   camel run integration.camel.yaml attendance-batch.camel.yaml --profile=prod --port=8080
   ```

   Use your actual lab credentials if different. Expect 12 routes. JBang may resolve Camel Mail and Groovy dependencies on first startup. Open `http://127.0.0.1:5173`, hard refresh (Ctrl+F5).

## Incremental attendance processing

PostgreSQL adds `sync_version` (current source version), `acked_version` (last successfully acknowledged version), and `last_sync_attempt` (prioritize fresh/unattempted work). Attendance inserts start at version 1 / acknowledged 0. Changes to attendance business fields or employee email advance the version. The source endpoint `GET /attendance/pending.csv?limit=100` uses an indexed pending condition `sync_version > acked_version`; its CSV includes `source_version`. The counts in HTTP headers are snapshot counts; they do not transmit all business data. The old full CSV endpoint is retained for diagnostics and compatibility, not used by the new integration. Configure the batch limit in `application.properties` (default 100); set `LAB_BATCH_LIMIT` in the frontend terminal to match if you change it.

Camel fetches the pending page, parses CSV, acquires a destination token only if rows exist, splits rows, validates and serializes JSON. The destination receives the version alongside the payload, accepts new IDs (201 CREATED), identical replays (200 ALREADY_APPLIED), and newer versioned changes (200 UPDATED). A stale or conflicting version returns 409. The acknowledgement contains the ID and source version; Camel verifies both and then calls the source `POST /attendance/{id}/sync-result` with success=true. The source atomically acknowledges only that version. A newer source version remains pending. On unsuccessful records it can record an attempt timestamp without clearing the pending version, improving fairness. A lost acknowledgement is safe to replay: the destination recognizes the same version and payload, and Camel can acknowledge it on the next attempt.

The first deployment deliberately treats all old rows as unacknowledged (version 1 / ack 0); existing SQLite records with matching payloads are adopted without duplicate insertion. Legacy mismatches produce a conflict requiring explicit reconciliation, rather than silently overwriting data. Initial reconciliation is one-time, in pages of 100; normal subsequent runs retrieve only new or changed/unacknowledged rows. You may run `./drain-pending.ps1` from the Camel directory to drain the baseline safely, stopping at a partial/error result. Do not blindly mark old rows acknowledged or reset the database. After the baseline, expect `NO_RECORDS`, `extracted=0`, `unchanged_skipped=1200` if the source is unchanged. A later insert or update should deliver just that pending row. A 200 `COMPLETED` report means the selected page completed, not necessarily the entire backlog; inspect `pending_not_selected` and refresh the source counters.

## Retry, failure notification and logs

Shared `direct:retry-http` route performs at most three attempts per HTTP operation, using preserved request body, method and whitelisted headers. Backoff defaults to 1 and 2 seconds. Retry only HTTP 500/502/503/504 or caught I/O transport errors. HTTP 400/404/409/422 are not blindly retried; HTTP 429 is logged but has no Retry-After policy in this version. `direct:protected-http` additionally reacquires the appropriate token once on HTTP 401 and repeats the protected operation; this is a separate retry cycle, not a global three-attempt limit. If refresh itself fails, the integration fails. OAuth client-credentials calls are reused, and tokens are not logged.

Batch has one SEDA consumer and sequential Splitter. A shared per-run atomic flag (Groovy expression in YAML) opens after a systemic delivery/ack failure, deferring remaining selected rows without sending them. They remain pending in PostgreSQL. One terminal email is attempted for an unsuccessful employee execution or partial/failed batch (not one per row). Logs distinguish SMTP acceptance and SMTP failure; notification failure does not overwrite the original integration response. New scheduled runs may send another alert if an outage persists; cross-run alert suppression is not implemented. Recovery uses manual retry or the next scheduler run, with pending version state persisted at source. For permanent invalid/conflicting records, fix the underlying issue before retrying.

Frontend: API shows actual source JSON, validated XML, destination GET JSON. Batch shows source total, pending count, acknowledged unchanged count, selected page, actual CSV sample and outbound JSON/ack for first three split positions, and sample destination GET. Logs tab lists Camel-written events with run ID, stage, HTTP status (0=no response), attempt number, expandable details, and retry buttons on terminal failures. No frontend transformation, retry policy or delivery orchestration is introduced. Event files are in `integrations/camel/evidence/events`, actual payloads in `evidence/payloads`, aggregate reports in `evidence/attendance-*.json`. The local console does not authenticate operators; keep all services loopback-bound, and do not expose captured business payloads externally. Files are not automatically pruned; configure retention before production use.

## Verification checklist (actual local results required)

- Existing API happy path: choose a pending employee, sync, inspect XML and readback. Verify source SYNCED.
- Batch baseline: run until pending is zero (100 per run; 1,200 matching legacy rows should be adopted in 12 pages if unchanged). Run again: NO_RECORDS; zero destination business POSTs. Destination count remains 1,200. Historical reports are retained.
- New attendance: use existing authenticated source POST `/attendance` with a unique employee/date and valid times. Fetch pending preview; run batch; verify created=1 and destination count increases once. Repeat: NO_RECORDS.
- Changed attendance: edit an existing synthetic attendance row's login/logout times through controlled SQL (using actual ID, preserving valid time constraints) or modify its employee email via source PATCH. The trigger advances the affected version(s). Preview should show only affected pending records. Run batch; verify UPDATED and destination GET; rerun: NO_RECORDS. No delete propagation is supported.
- Temporary fault: stop only destination Uvicorn. From project root set `$env:LAB_FAIL_KIND='employees'; $env:LAB_FAIL_POSTS='2'; $env:LAB_FAIL_STATUS='503'`; run `python -m uvicorn destination.fault_target:app --host 127.0.0.1 --port 9083`. Trigger an employee sync; verify RETRYING attempts 1/2 then successful attempt 3 and no terminal failure email. For attendance use `LAB_FAIL_KIND='attendance'` with at least one pending record.
- Persistent fault: set `LAB_FAIL_POSTS='-1'`, restart fault wrapper, trigger. Verify EXHAUSTED and terminal failure; check Mailpit inbox and EMAIL_SENT event. For batch, verify remaining selected rows DEFERRED, one email per run, no source ack for failures. Stop fault wrapper and restore normal `destination.target_api:app`, then rerun pending work to recover.
- OAuth: use `LAB_FAIL_STATUS='401'`, `LAB_FAIL_POSTS='1'`, `LAB_FAIL_KIND='attendance'` or `employees` (not `token`) to test one fresh token acquisition and a successful repeat; persistent 401 should fail and alert. Invalid client credentials should produce a failed token acquisition without repeated credential retries.
- Regression tests: `python -m pytest destination/tests/test_target.py frontend/tests/test_console_delta.py -q`. The local environment here ran nine tests successfully (SQLite and mock proxy). Live PostgreSQL migration/triggers, Camel 4.22 route loading, Groovy flag, FreeMarker and SMTP execution still require testing on your machine; no Camel or PostgreSQL runtime is available in the authoring container. YAML/Python/JS syntax checks are not end-to-end validation.

## Scope / tradeoffs

This is a local single-worker POC; no distributed lock, CDC stream, durable broker, real corporate SMTP or production security. Deletions, source database restores/version resets, multi-writer target edits, employee change/upsert semantics, persistent email delivery retry, and selective replay by arbitrary attendance ID are not implemented. Batch recovery re-extracts the bounded pending queue, not the full dataset; fresh work is prioritized, so a particular failed ID may need several runs. SQLite stores payload JSON plus versions, and legacy unversioned requests retain original strict duplicate/conflict semantics. Source metadata counts still scan table/index for counts; at enterprise scale use operational counters or separate monitoring queries, partitioning and a durable outbox/CDC pipeline. SOAP and WSO2 comparative work are separate, not included here.

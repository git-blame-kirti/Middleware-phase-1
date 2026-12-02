# POC 04 — Live change-management demonstration

## Purpose

Demonstrate how a working integration is changed, validated and rolled back. The two hypothetical business requests are CR-01 (batch capacity 50 → 100) and CR-02 (add `EmployeeCode` to the employee XML contract). The normal UI is identical to the previous POC04 release. No feature was added to the operational frontend. The separate release utility is a local engineering tool, not an integration endpoint or operator control.

## One-time preparation

1. Stop the existing application services, back up your current project, and merge this ZIP into the existing inner `employee-api` directory. Do not replace the database, virtual environment or historical evidence. Keep the compatible `destination/target_api.py` from this release deployed throughout the exercise. Start Docker Desktop and run `start-demo.cmd` once. If the system is already running the exact preceding POC04 code, stopping Camel and copying the new utility/profile files is sufficient; the compatible destination, source and frontend code are unchanged from that release.
2. Open `http://127.0.0.1:5173/`. Double-click `change-management.cmd` in the project root. Leave that menu open. It uses standard Python only and does not run an unsigned PowerShell script or change the execution policy.
3. Ensure the source has enough pending attendance to capture ordinary batches of 50 and 100. No reset is performed by the tool. A full backlog is not required, but a smaller page cannot establish the requested capacity. Use an unchanged employee who does not yet have `EmployeeCode` stored at the destination. If every employee is already enriched, use a new authorized synthetic test employee or existing archived evidence outside this utility; do not delete production or demo records simply to obtain a clean baseline.

## Live sequence

| Phase | Action in local engineering utility | Action in existing UI | Expected evidence (not guaranteed results) |
|---|---|---|---|
| Baseline | Stop only Camel with Ctrl+C. Choose **1**. Double-click `start-camel.cmd` and wait for health UP. | API: synchronize a previously un-enriched employee. Batch: fetch and run ordinary pending batch. Menu: **4**. | V1 outbound XML has six fields; readback has no EmployeeCode. Up to 50 rows extracted. Capture identifies the actual employee ID. |
| Updated | Stop only Camel. Choose **2**, then double-click `start-camel.cmd`. | Select the same employee (ALL or SYNCED filter). Synchronize; fetch and run ordinary batch. Menu: **4**, then **5**. | V2 outbound and readback include `EMP-{id}`. Up to 100 rows extracted. Report compares the same unchanged employee and actual run IDs. |
| Rollback | Stop only Camel. Choose **3**, then double-click `start-camel.cmd`. | Synchronize the same employee again. If useful, run an ordinary batch. Menu: **4**, then **5**. | Outbound XML returns to six fields, batch limit returns to 50; destination retains the previously stored EmployeeCode. |

Do not restart the full launcher between phases. Only Camel needs to restart after a release change. This keeps PostgreSQL, destination storage, existing mock-incident counters, Mailpit and frontend running. Never change the contract files while Camel is running. Stop a starting Camel process too, even if its port is not yet open; the port guard cannot detect all startup states. `start-camel.cmd` uses the same synthetic credentials and Camel working directory as the existing launch commands; supply your own environment settings if locally customized.

The utility automatically selects the latest eligible successful employee run after each profile application. It rejects a V1 baseline already enriched at the destination, a later run for another employee, changed source business fields, missing readback or an incorrect contract. If capture fails, inspect the ordinary UI and retry the appropriate employee. Batch evidence is optional; if omitted, the report states that it is not captured. Use ordinary batch execution, not the single-record recovery action, for capacity demonstration. Seeded mock incidents can cause 207 PARTIAL; extraction size is separate from acknowledgement count. Do not report a partial batch as wholly successful.

## Present in three minutes

1. Show baseline capture and source-to-destination XML in the existing API tab; show the selected attendance page of 50.
2. Explain the approved hypothetical change: externalized capacity plus one new XML field. Apply the release while Camel is stopped; restart and repeat the same workflow, same employee. Show actual transformed XML, destination readback, selected page and batch result.
3. Open **5 — Open comparison report**. Show the run IDs, exact XML diff, extraction counts, source acknowledgement and changed-file list. Explain that the source API/database, frontend, retry and notification paths did not need redevelopment. Demonstrate rollback if time permits.

## Evidence and safety

The utility writes local `change_management/evidence/state.json`, profile backups, and `POC04-evidence.html`. The HTML is an offline evidence document, not a new operational UI. It contains actual local payloads and should stay within the evaluation environment. It is generated only after capture; this ZIP includes no fabricated run evidence. Backups may include local configuration values, so do not commit them or distribute them. The switch refuses unknown custom contract files rather than overwriting them; it changes only the `batch.limit` line in application.properties and preserves all unrelated settings. Destination V1 compatibility is intentional; rollback does not erase the newly enriched stored value. Rollback requires captured baseline and updated phases. If the updated deployment fails before capture, stop Camel and use the original V1 files as described in CHANGE_MANAGEMENT.md or restore the relevant backup; no successful update is required to recover manually. The menu deliberately treats evidence-backed rollback as a separate demonstration phase.

## What is and is not verified

28 automated tests passed: 24 existing destination/frontend tests and four additional release-control/evidence tests using temporary directories and synthetic test fixtures. No live Windows launcher, Camel, PostgreSQL or SMTP tests were performed in the build environment. No timing/throughput/downtime measured. This is a maintainability evaluation of Camel, not a completed WSO2 comparison. See CHANGE_MANAGEMENT.md for the underlying technical changes.

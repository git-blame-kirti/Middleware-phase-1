> **Dev-server release:** the "updated" configuration is now v2 / batch limit **150** (it was 100 when this demo was written). Figures below that mention 100 describe the original laptop demonstration; substitute 150, and see `RELEASE_NOTES.md`.

# Enterprise integration middleware — operational demonstration

## Install and launch once before the meeting

1. Stop the old Source API, Destination API, Camel and Frontend processes. Leave Docker Desktop running. Back up the existing inner `employee-api` directory, including its SQLite database and Camel evidence.
2. Extract this ZIP into a temporary folder. Copy the contents of the enclosed `employee-api` folder into the existing inner project directory and allow replacement of source files. Do not delete the old directory or reset any database. The archive excludes runtime state, virtual environments and old evidence.
3. Double-click `start-demo.cmd`. The launcher starts the existing PostgreSQL container, starts/creates Mailpit, prepares mock downstream incidents against actual pending source IDs, starts the four services, and opens the console. No further terminal commands are needed during the demonstration. Keep the service windows running (minimize if desired). Docker Desktop, Camel CLI, Java and the existing Python environment are prerequisites.
4. Confirm all three health indicators are UP. The **Email notifications** hyperlink opens Mailpit in a separate browser tab. Mailpit captures local SMTP messages, not corporate email.

The existing DB must have the incremental schema. If the launcher reports it missing, apply the additive `delta.sql` before the meeting. Do not run `seed.py --reset` or `init.sql` on the existing database. If Python dependencies are missing, install `requirements.txt` in the existing environment. Do not bypass corporate execution policies.

## Preconfigured incidents (test environment only)

The launcher queries the first five pending attendance IDs in the same ordering as the source CSV API, and the first five pending employee IDs in the same ordering as the API list. It seeds the following independent downstream rules before the services launch. The user never chooses a failure code or delivery type in the operational UI. The normal source records and stored destination data are not modified.

| Position at startup | Condition | Expected Camel handling |
|---|---|---|
| 1 | No fault | Deliver normally, acknowledge and log |
| 2 | Two actual HTTP 503 responses from mock registry | Retry twice; third attempt succeeds |
| 3 | One actual HTTP 401 response from mock registry | Acquire a fresh access token and repeat protected request |
| 4 | One actual HTTP 422 business rejection from mock registry | Reject without retrying that HTTP response; leave pending / failed |
| 5 | Three actual HTTP 503 responses from mock registry | Exhaust the three-attempt policy; log, retain pending and notify support |
| Others | No fault | Normal delivery, subject to batch outage guard |

The 401 and 422 are simulated downstream conditions, not genuinely expired tokens or corrupt source data. The prolonged 503 is sustained for all attempts of the initial retry cycle; the mock upstream recovers on the next delivery request. The 422 business condition also clears after its initial rejection, allowing subsequent operator recovery. These are deterministic, process-local test fixtures, not production fault rules. The launcher reseeds against current pending IDs when restarted; do not restart or consume the fixture records before demonstrating if you want the same incidents. Fewer than five pending IDs means some cases cannot be seeded. The first batch is deliberately mixed, not a guaranteed 200-only normal batch.

## Browser-only demonstration

1. API integration: select the first pending employee and click Synchronize through Camel. Inspect source JSON, transformed XML, destination readback. Repeating the same unchanged record tests idempotency (200 ALREADY_APPLIED). The next pending employee selections will encounter the preconfigured incidents. Select FAILED filter to inspect failed employees and retry normally after mock recovery.
2. Batch integration: click Fetch pending changes, then Run pending batch. Camel extracts up to 100 rows and independently handles all conditions. With at least 100 valid pending rows and the planned order unchanged, expect 3 acknowledgements, 1 rejected, 1 failed, 95 deferred by the existing outage guard, and HTTP 207 PARTIAL. The actual report and database counts, not these predictions, are authoritative. A 200 idempotent replay counts as success.
3. Integration logs: choose Retries / exhausted to see the initial 503, bounded retry events and EXHAUSTED. Choose Failures / conflicts to inspect terminal row events. Select Notifications to inspect EMAIL_SENT/EMAIL_FAILED. Expand a log entry to see record ID, stage, status and run ID. Batch summary includes the first failure and unresolved delivery failure when present.
4. Click Email notifications in the workspace header. Verify the actual message in Mailpit and match the batch run ID. One consolidated alert is generated per partial batch; API failures use their own alert route. No fake emails or canned log results are displayed.
5. Recovery: expand a terminal attendance failure/rejection in Integration logs and click Retry attendance #ID. This sends a pending-only single-record recovery request through the same Camel batch worker. No bypass of transformation, validation or acknowledgement. The test fixture has already simulated resolution, so it can succeed on this later attempt. Repeat for the rejected record if needed. Run pending batch again to process deferred and other pending work. Failed source records are rotated to the back of the ordinary pending queue; targeted recovery avoids waiting for that queue to drain. The UI refreshes the batch counts every five seconds while visible, except during a manual execution.

## Scheduling and normal production-like mode

`camel.main.autoStartupExcludePattern=attendance-batch-schedule` in `integrations/camel/application.properties` keeps the timer off during the controlled demonstration. Batch size 150 is shared with the frontend. For a separate scheduled demonstration, comment out the exclusion, adjust the period if required, restart Camel and inspect a real `SCHEDULED` report. Restore exclusion before the mixed demo. No live scheduler toggle is provided. The operational console always has only API, Batch and Integration Logs tabs.

For a no-fault run outside this test demo, start `destination.target_api:app` instead of `destination.fault_target:app`. Running the wrapper alone without `LAB_SEEDED_INCIDENTS` also forwards all requests normally; use the launcher to populate incidents. Keep the wrapper on loopback with a single worker. No runtime fault-control API is provided.

## Verification boundary

18 destination/frontend tests passed against temporary SQLite and mocked proxy transports. They check real mock HTTP responses, eventual recovery, duplicate handling, genuine underlying validation, absent fault controls, targeted recovery forwarding and link markup. Python compilation, YAML parsing and JavaScript syntax were checked. Camel CLI, Docker/PostgreSQL, FreeMarker rendering, Windows launch and actual SMTP receipt could not be executed in the build environment. Run the live system on the laptop before presenting. This is a local synthetic POC, not production recovery infrastructure.

## POC04 change management
See `CHANGE_MANAGEMENT.md` for the v2 employee contract, the 50-to-100 configuration change, test evidence and rollback.

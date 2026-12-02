# Presentation guide — WSO2 evaluation

## Before the meeting

Start the WSO2 stack and open http://localhost:5174. Ensure Source, MI and Destination are UP. Confirm contract v1 and scheduling disabled. Keep the notification inbox http://localhost:8026 available in a second tab. Start Camel separately only if you need a live comparison; its services use different host ports and data.

Do not run all test scenarios immediately before the presentation without checking their effect: tests create records, advance checkpoints and consume predefined incidents. `python wso2_launcher.py rearm` resets destination incident counters while retaining business records. For a completely fresh 1200-row attendance demo, use a separately extracted project and a deliberately distinct Compose project name, or intentionally reset only the WSO2 data after backing up evidence. There is no automatic reset button.

## Opening explanation (30 seconds)

> “The business scenario is the same as our Camel implementation: a source employee and attendance system sends data to a destination registry. This version runs the integration inside WSO2 Micro Integrator. The source uses PostgreSQL and the destination uses SQLite. This console provides controls and displays actual integration evidence.”

Show all three service health cards. Explain that the WSO2 source and destination are isolated from Camel so demonstration runs do not consume Camel's pending data.

## POC 1: read → transform → deliver → verify (2 minutes)

1. Open Employee API. Select employee **11** and click Sync employee.
2. Open the run evidence. Show `source.json`, `outbound.xml` and `readback.json`.
3. Point out the native JSON-to-XML mapping and XSD contract. The destination is a REST API receiving XML; this is not a SOAP implementation.
4. Show the successful source acknowledgement. Explain: “A successful HTTP write is insufficient by itself; the integration verifies the destination's values before acknowledging the source.”
5. Sync 11 again. Show `ALREADY_APPLIED` and that no second destination row was created.

## POC 2: incremental attendance batch (2 minutes)

1. Open Attendance batch. Show total, pending, acknowledged and selected page (maximum **50**).
2. Click Run next 50 records. On the first fresh incident run, expect **48 created, 1 rejected, 1 failed**. The transient failures in rows 2 and 3 recover within this run.
3. Open evidence. Show CSV input, a row's JSON, readback, and the final summary.
4. Explain: “Each source version is acknowledged separately. A failed row remains pending. A newer change increments its version and becomes eligible again.”
5. Explain the schedule, then enable it only when ready. It invokes the same sequence every five minutes; enabling uses the task's existing cadence. Disable it again before POC 4.

A previously used environment may show different created/already-applied counts. Present the actual report; do not promise the fresh-environment numbers after prior runs.

## POC 3: failures and safe recovery (3 minutes)

Use the employee IDs for a compact, repeatable demonstration:

| Action | Evidence to show | Explanation |
|---|---|---|
| Sync 12 after rearming | Target attempts 503, 503, 200/201 | Transient outage; bounded retry succeeds. |
| Sync 13 | Target 401, token refresh, target 200/201 | One authentication refresh and replay. |
| Sync 14 | One target 422 | Business rejection; do not repeatedly retry invalid data. |
| Sync 15 | Three target 503s | Budget exhausted; durable failure and notification. |
| Open Runs & recovery | Failed record, stage, HTTP status | Operator can identify exactly what failed. |
| Open notification inbox | Captured SMTP message | Local email delivery is demonstrated; no real mailbox is used. |
| Recover 15 | Successful run and cleared current failure | Incident is now consumed; re-read source and retry safely. |

If asked “Are retries implemented by the UI or FastAPI?”, answer:

> “No. The fault API only simulates downstream behavior. WSO2 owns retries through the reusable transport mediator. Synapse sequences own the workflow, transformations, validation, readback and acknowledgement.”

Be candid about the extension: the deterministic per-request retry and evidence behavior uses small custom Java Class mediators. Their maintenance cost belongs in the comparison.

## POC 4: baseline → v2 → rollback (3 minutes)

1. Open Change management; capture the v1 baseline. The tool actually syncs employee 11.
2. Expand baseline evidence: six-field outbound XML and artifact hash.
3. Deploy & verify v2. Show verified release status, elapsed time, diff, and the real seven-field payload containing `EmployeeCode`.
4. Show destination readback `EmployeeCode: EMP-11`.
5. Rollback & verify v1. Show the outbound XML again has six fields; destination enrichment is retained.

Explain the maintenance boundary:

> “The HTTP workflow and API remain the same. We replace one versioned mapping/validation sequence, drain work before deployment, verify the live version and payload, and retain hashes and evidence. A failed verification attempts to restore the previous artifact.”

The batch page size remains 50 in this WSO2 demo. Do not say its change scope is identical to Camel's additional 50→100 page-limit exercise.

## Closing explanation

> “All four local POC workflows are implemented and native-runtime behavior has been tested. The evidence records both successes and failures. The next decision belongs to mentor review and GCP validation: security integration, supported patching, multiple replicas, durable shared operational storage and performance under representative load.”

## Likely questions

**Why a separate UI?** It keeps the WSO2 evidence, controls and data independent while retaining Camel's interface.

**What prevents duplicates?** Destination business identity and payload/version checks. HTTP retries alone do not provide exactly-once delivery.

**What if the destination commits but acknowledgement fails?** The source remains eligible. Replaying returns ALREADY_APPLIED and can complete the source checkpoint.

**What if the source changes during delivery?** Attendance acknowledgement is versioned; an older acknowledgement does not clear a newer source version.

**Does rollback remove EmployeeCode from the database?** No. It restores the old integration contract and preserves already-written enrichment.

**Is this production-ready?** It demonstrates production engineering practices for a local POC. It does not claim that enterprise security, HA, GCP operations or load testing have been completed.

**Why not use only built-in mediators?** Built-ins perform mapping, validation, flow control and scheduling. Reusable Java transport/operations components provide the same explicit retry and evidence policy across both POCs. That choice trades extra code maintenance for a clear, testable policy.

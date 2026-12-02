# POC 04 — Live business change, impact assessment and rollback

## CR-03: Overtime review before automatic attendance transfer

The earlier POC 04 (batch limit 50 -> 100 and EmployeeCode XML contract V2) remains implemented. This release adds a visibly different business behavior to the same attendance integration. This is a hypothetical HR policy in the synthetic lab, not an Inspira requirement or a claim about employment law.

- V1 (initial active policy): every otherwise valid attendance record is eligible for ordinary delivery.
- V2 (approved change): a record with hours_worked strictly greater than 9.00 is held for review. Exactly 9.00 is eligible. The threshold uses the rounded hours supplied by the existing source CSV.
- No source or destination API contract or database schema changes are required for CR-03. Existing OAuth2, bounded retry, idempotency, outage guard and email routes remain. Business holds do not by themselves trigger technical failure email; technical errors still follow the existing alert behavior.

## Install once

Stop the old source, destination, Camel and frontend processes, back up the existing project, and merge this ZIP's employee-api contents into the existing inner employee-api folder. Keep the existing virtual environment, PostgreSQL container, SQLite state and evidence. Start Docker Desktop, then double-click start-demo.cmd. The new Camel route must be loaded once before using the new tab. The ZIP starts at policy V1; subsequent policy changes take effect at the start of the next batch without restarting the services. The local scheduler remains excluded by the existing configuration. The Mailpit link remains in the header.

If you use individual manual startup commands, use the same existing operational launch process and run Camel from integrations/camel (the same working directory as its other templates). Do not change corporate PowerShell execution policy. The full launcher seeds POC03 test incidents before processing; the policy demo itself does not choose or inject errors.

## Presentation sequence (about five minutes, subject to live run time)

1. Open Change management. Show the original V1 and proposed V2 side by side. Explain the new HR requirement.
2. Click Assess pending records. This reads the actual pending CSV page through the source API and shows which rows would exceed nine hours; it does not deliver or change records. If no such record is present, choose a later pending page by performing ordinary batches, or use fresh synthetic attendance records. No database reset is performed by this release.
3. Click Deploy approved V2 change and confirm. Show the active configuration revision. Explain that the next batch loads a single snapshot so the policy cannot change halfway through that batch.
4. Click Open batch integration, then Run pending batch. Show the real result. Some valid rows will be acknowledged, while rows exceeding nine hours that reach the policy branch are held. POC03 simulated incidents and the outage guard may defer rows before they reach the policy branch; if necessary, run another batch after the failure has been resolved. The impact estimate is not a guarantee of execution counts.
5. Return to Change management. Refresh evidence; select the completed V2 run in the execution drop-down. Locate a REVIEW_REQUIRED record. The captured report contains its attendance ID, source version, hours, policy revision and target HTTP 0 (no destination delivery for this row). The source checkpoint is not advanced. A hold is not a malformed record or an HTTP failure. The prior destination version, if one exists, is not erased.
6. Click Rollback to V1 and confirm. The rollback is an actual atomic replacement of the active policy file. Select the same V2 execution in the report drop-down and click Retry after rollback for one held row. This calls the ordinary targeted pending-batch endpoint, not a separate integration or a manufactured success. If an independently seeded incident affects it, handle that incident normally and retry when appropriate. A stale/changed/already-acknowledged record will not produce a false comparison.
7. Open Same-record rollback evidence. It displays matching attendance ID AND source version AND hours that were held in V2 and then actually acknowledged by Camel under V1. A CREATED, UPDATED or ALREADY_APPLIED outcome is acceptable, because the destination remains idempotent. If no successful matching pair exists, the screen explicitly says so.
8. Optionally return to API integration and synchronize an employee. Existing EmployeeCode transformation/readback remains intact. Open Integration logs to inspect the new Business review filter; technical errors still use the original error and email paths.

Do not assert that all holds must appear in the first run or that throughput doubles. The prior batch-size change remains configured at 100 and the selected page may contain fewer records. A genuine completed V2 run and a later V1 recovery are necessary before claiming successful live rollback.

## How it works

`integrations/camel/attendance-policy.properties` is the active release record. `frontend/console.py` accepts only V1 or V2, requires the current revision and local console header, and atomically replaces that file. The timestamp and previous release are included. A single local frontend process is assumed. This is not a production authorization, approval, or change-audit system.

The `attendance-batch-worker` route loads the properties once per run in POLICY_LOAD. Invalid or missing policy data fails the run before extraction. The `attendance-row` route validates the existing CSV shape, then applies the policy before destination POST. V2 holds the row by setting REVIEW_REQUIRED/BUSINESS_POLICY, logging the event, and using the existing source sync-result(false) operation to record an attempt without advancing the acknowledgement checkpoint. The existing destination delivery and source success-ack path is bypassed for held rows. The source attempt marker may change queue ordering; if the attempt-marker request fails, the record remains pending. Technical failures can still open the existing outage guard. Held records do not open it. All selected rows are accounted for in the actual report. A review-only batch returns HTTP 207 with REVIEW_REQUIRED; mixed technical exceptions return PARTIAL and retain technical notification behavior.

The report template adds the policy version, revision, review count and per-row hours. The UI reads up to 20 recent policy-aware reports; earlier POC reports remain accessible through the original evidence mechanisms. The impact estimate reads actual source CSV and evaluates only the duration threshold; it does not implement the full Camel workflow.

## Scope and limitations

- The V1 and V2 logic is implemented in the new Camel route release. Activation/rollback of these two approved policies is config-only after deploying this release; adding a third policy or changing the approved nine-hour rule would require a further code review/release.
- Rolling back the policy affects subsequent executions, not the data already delivered. There is no per-record approval workflow or immutable audit ledger in this educational POC.
- Existing real integration incidents are deliberately simulated in the mock destination; they can affect the policy demonstration. The policy itself does not generate simulated HTTP errors.
- The frontend is local-only, not an enterprise change administration portal. Production requires authenticated authorization, formal approvals, version-controlled releases, durable audit, observability and operational runbooks.
- Python automated tests (29 total) cover destination/frontend regression, policy publication/rollback, stale revision rejection, CSV threshold boundary and evidence retrieval. Python/JavaScript syntax and YAML structure checked. No Camel/Groovy/FreeMarker runtime, PostgreSQL, SMTP, Windows launcher or browser end-to-end verification was possible in the build environment. Run the above acceptance sequence on the Windows lab before presenting as verified.

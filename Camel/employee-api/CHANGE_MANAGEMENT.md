> **Dev-server release:** the "updated" configuration is now v2 / batch limit **150** (it was 100 when this demo was written). Figures below that mention 100 describe the original laptop demonstration; substitute 150, and see `RELEASE_NOTES.md`.

> **Presentation-ready workflow:** use `POC04_DEMO.md` and `change-management.cmd` for the version switch, actual evidence and rollback. The technical description below remains applicable.

# POC 04 — Change management and maintainability

Baseline: employee-api-operational-demo.zip. Release: POC04 (v2 employee mapping, batch limit 150). The earlier API, batch, exception and notification UI is unchanged. Both changes are hypothetical business change requests for this synthetic evaluation, not requirements supplied by Inspira. No database reset, schema migration or bulk employee rewrite is required.

## CR-01 — Increase incremental batch page size from 50 to 100

Business request: increase the maximum attendance records fetched per ordinary batch from 50 to 100 to reduce the number of batch invocations for a backlog. This is a capacity configuration change, not evidence that throughput or latency improves.

Change exactly one line in `integrations/camel/application.properties`: `batch.limit=50` becomes `batch.limit=150`. Existing `attendance-batch.camel.yaml` uses `{{batch.limit:50}}` in the extraction URL; the 50 is a fallback only. The existing frontend reads the same property when requesting its CSV preview. The source API already permits 1–500. Targeted recovery remains limited to one record. No change to either API, batch route, DB, or frontend code is needed for this CR. Restart Camel after changing the property; do not execute a batch between editing and restarting, since the frontend reads the file on request while Camel resolves it at startup. Refresh preview afterwards.

Example: with 1,150 pending, one clean run of 50 would leave 1,100; a clean run of 100 would leave 1,050. In the mixed fault fixture, acknowledgement may be smaller than the selected page. Capture the actual `extracted`, `processed`, success/failure/deferred fields and before/after pending counts; never assume 100 successful acknowledgements. With all 100 valid pending rows and the initial five mixed fixture positions, the expected partial result is 3 acknowledged, 1 rejected, 1 failed and 95 deferred. Scheduler exclusion remains unchanged. Revert the single line to 50 and restart Camel to roll back CR-01.

## CR-02 — Add EmployeeCode to employee XML contract

Business request: downstream HR registry needs a stable employee reference in addition to its numeric ID. In this synthetic lab, the chosen code rule is `EMP-` plus the existing positive integer source ID (example: ID 14 becomes EMP-14). This is a derived integration identifier, not a real HR employee code. No source DB or source API changes are needed.

Example original payload (illustrative data):

```xml
<EmployeeRecord>
  <EmployeeId>14</EmployeeId>
  <FullName>Asha Rao</FullName>
  <Email>asha.rao@example.com</Email>
  <Department>Engineering</Department>
  <Designation>Analyst</Designation>
  <Status>ACTIVE</Status>
</EmployeeRecord>
```

New payload includes `<EmployeeCode>EMP-14</EmployeeCode>` after Status. Source JSON still contains `id: 14`; Camel FreeMarker derives the additional field, the v2 XSD requires the code and checks its format, and the destination additionally checks that the code matches EmployeeId. Camel independently GETs the saved record and checks all seven fields before source acknowledgement.

Changed runtime files:
- `integrations/camel/employee.xml.ftl`: one new mapping line.
- `integrations/camel/employee.xsd`: new code type and required element.
- `integrations/camel/integration.camel.yaml`: calculate expected code and compare actual destination readback to it before acknowledging.
- `destination/target_api.py`: compatible v1/v2 parsing; safe additive enrichment of previously stored employees; v2 code/ID consistency validation. SQLite storage already holds JSON, so no new column or table. Existing business data conflicts still return 409.

Deployment: deploy updated destination first (it accepts v1 and v2), then stop Camel, update all three Camel files together, and restart Camel. Restart destination for Python changes. No change to source or frontend required. Do not independently swap only the template or XSD. The full ZIP includes the changes; use the launcher after stopping old services. Do not delete any database or evidence.

Destination outcomes: new v2 record -> 201 CREATED; identical v2 replay -> 200 ALREADY_APPLIED; identical existing v1 data plus valid new code -> 200 UPDATED (same row); old v1 replay after upgrade -> 200 ALREADY_APPLIED, preserving the added code; differing business data -> 409; invalid/mismatched employee code -> 400. The compatibility receiver intentionally accepts v1 during migration; the v2 Camel XSD requires the new field. The existing UI shows the actual outbound XML and independent destination JSON readback. The source sync result reports status and target HTTP code, not the destination POST result label; automated destination tests assert the labels. Do not claim UPDATED from HTTP 200 alone.

### Demonstrate before/after with actual system evidence

1. Preserve existing evidence from a v1 run. If none exists, keep the new compatible destination running, stop Camel and copy the three v1 files from `change_management/v1/` to `integrations/camel/` as a set. Start Camel. Pick an unchanged employee and sync; capture outbound XML/readback and run ID. If a seeded incident occurs choose an unaffected employee or retry after resolution. If the employee already has v2 data, legacy readback can retain the code; choose an un-enriched record for a clean comparison. If you want baseline batch size too, set batch.limit=50 and restart.
2. Stop Camel. Apply the three v2 files from the original POC04 ZIP (save a copy before step 1). Set batch.limit=150 if desired. Restart Camel in its normal directory. Do not restart the destination or launcher just for the mapping/config comparison: that would reseed mock incident counters.
3. Select the same unchanged employee using ALL or SYNCED filter. Synchronize. Capture new XML, readback containing EmployeeCode and `readback_verified: true`. Existing employee is enriched without duplicate row; repeat once to verify persistence and unchanged result. If existing source data differs from destination, 409 is expected; choose an unchanged record instead of overwriting.
4. Batch tab: fetch pending changes and run an ordinary batch. Show Selected page up to 100 and actual run evidence. The partial mixed result is not a regression if seeded incidents occurred. Check logs and Mailpit as in POC03.
5. Record actual implementation/deployment time, service restart interval and test run IDs. No measured downtime or performance claim is supplied by this release.

### Rollback

Keep the compatible v2 destination deployed. Stop Camel, restore `employee.xml.ftl`, `employee.xsd` and `integration.camel.yaml` from `change_management/v1/`, restart Camel. For CR-01 independently set batch.limit=50, restart Camel and refresh preview. Do not replace the destination with its original v1 code once enriched records exist: the original digest comparison would reject v1 replays of enriched data. The compatible destination preserves enriched records even with the older Camel sender. This is a functional rollback of the integration contract, not a destructive rollback of stored data.

## Evaluation and evidence

Five runtime files changed across the two CRs; tests and documentation are additional. Zero source, frontend runtime, attendance route or DB schema files changed. CR-01 is a single configuration edit; CR-02 is four runtime files spanning mapping, schema, route verification and consumer compatibility. No new integration route or service introduced. The change still requires coordinated deployment and a restart of the affected Camel runtime; it is not hot-swapped or zero-downtime. This measures maintainability on Camel only, not superiority to WSO2.

Verification performed in build environment: 24 destination/frontend tests, including actual temporary SQLite HTTP persistence, safe upgrade, replay, conflict, invalid code, v1/v2 XSD checks (lxml), mocked frontend request forwarding for 50/100, and prior seeded HTTP incident tests. Python and YAML syntax checks. Live Camel, FreeMarker, source PostgreSQL, SMTP, Windows launcher and browser end-to-end execution not tested here. Existing source API tests require PostgreSQL and were not run. Use actual laptop run IDs and measurements to complete acceptance.

# Verification report — final WSO2 package

Completed: 2026-12-01T02:24:37.553738+00:00 (UTC; 1 December 2026 in India).

## Outcome

All four integration scenarios are implemented. The final native-runtime checks passed. This records the limits of actual verification; it is not production certification.

| Verification | Actual result |
|---|---|
| Python regression suite | **88 passed**, including original source/destination/Camel-support tests and WSO2 console/notifier tests. Two test-framework deprecation warnings; no failures. |
| JavaScript CSV/validation suite | **17 passed** |
| Native runtime assertions | **31 passed**; see `native-results.json` |
| Repeatable live acceptance suite | **14 passed**; actual API, payload, recovery and deployment checks |
| Console interaction checks | Five views, live MI sync and evidence display passed DOM/API checks; dialog behavior used a DOM shim |
| Docker Compose resolution | Passed using Docker Compose 2.39.1 |
| Compiled extension | Built from supplied Java source against the actual MI 4.5.0 runtime, deployed and executed |
| Native task scheduler | A real scheduled 50-record batch completed at the configured 300-second cadence |
| Notification handoff | Actual local Mailpit SMTP delivery and persisted receipts verified |

## Runtime and provenance

- WSO2 MI 4.5.0 official binary distribution.
- Temurin JDK 21.0.13.1; Python 3.12.14.
- PostgreSQL 17.12 for the native tests; the delivery Compose file pins PostgreSQL 16. Both use the supplied schema, but the Compose/PostgreSQL 16 combination was not executed here.
- Destination: original SQLite-backed FastAPI mock and its predefined fault middleware.
- SMTP: Mailpit 1.34.0, local capture only.
- Fresh, isolated synthetic source database; no user database or real external enterprise service was accessed.

## Critical behaviors confirmed

- No startup-triggered batch; scheduling starts disabled and is disabled again after an MI restart.
- OAuth2 on both APIs; one refresh after a seeded 401.
- Exact source JSON → native XML mapping/XSD → destination readback → source ACK.
- XML escaping preserves ampersands, angle brackets and original text.
- Explicit retry counts for transient HTTP errors and socket failures; business errors are not retried.
- Fresh attendance batch: 48 successes, one rejected row, one exhausted failure; targeted recovery succeeds.
- Duplicate writes do not create another destination record.
- Lost source ACK replays as ALREADY_APPLIED; a new attendance version updates the existing record.
- Concurrent manual commands cannot overlap.
- Failure records persist, and successful recovery removes only current failure state while retaining history.
- Real v1 → v2 → v1 deployment cycle, source-field comparison, captured payloads, artifact hashes and rollback verification.
- Evidence files explicitly grant access to the shared filesystem group used by the Docker services.

## Selected direct evidence

| Evidence | Reference |
|---|---|
| Scheduled batch | `evidence/runs/acaf4bcd-3664-43bc-b888-09b7c38a6920.json` |
| Native assertions and run IDs | `native-results.json` |
| Deployment results | `evidence/changes/` |
| Per-attempt HTTP history | `evidence/events/` |
| Source / outbound / readback payloads | `evidence/payloads/` |
| Queued and delivered notifications | `evidence/outbox/`, `evidence/notifications/` |
| Original test output | `python-test-results.txt`, `javascript-test-results.txt`, `ui-dom-results.txt` |

The verification evidence is separate from the empty working demo evidence directory. The console will show **your new runs**, not preloaded test results.

## Explicitly not verified here

- Docker engine execution and Windows double-click behavior. The environment had no Docker daemon. Compose resolved correctly, and the underlying native services ran successfully.
- Pixel-level browser layout and accessibility testing. Chromium could not create its required Unix-domain socket under the hosted execution policy. DOM/API checks passed; `console-preview.html` is a static review snapshot, not a browser screenshot.
- Production TLS/IAM/secrets, multiple replicas, load/capacity, long outage retention, enterprise SaaS connectivity, SOAP or GCP deployment. See the phase-2 boundaries in the README and evaluation.

## Preservation check

All 57 supplied project files were compared with the original archive. Only `.gitignore` was extended to exclude new WSO2 runtime data. Camel's implementation and UI, the source API, destination business rules and original scripts remain byte-for-byte unchanged.

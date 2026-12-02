# Release notes - dev-server alignment (Camel matches WSO2)

* **Defaults changed to match the WSO2 stack:** employee contract v2 (`EmployeeCode`) and batch limit **150** are now the active Camel configuration, the change-management "updated" profile is v2/150, and `change_management/v1` remains the baseline/rollback (v1/50). The tool's baseline and rollback phases still switch Camel back to v1/50.
* **OAuth token cache:** `direct:source-token` and `direct:target-token` reuse the last token (Camel global variables `srcToken`/`tgtToken` with an expiry stamp) until `token.cache.seconds` (570) has passed. A 401 still forces one refresh (`*-token-fetch` routes) and replay. All three route sets (active, `v1/`, `v2/`) carry the same change.
* **Docker:** `integrations/camel/Dockerfile` (official `apache/camel-jbang:4.22.0`) and a `camel` profile in `docker-compose.yml` (Linux, host networking).
* **Configurable endpoints and ports:** `LAB_SOURCE_URL`, `LAB_TARGET_URL`, `LAB_SMTP_HOST`, `LAB_SMTP_PORT` are read by `application.properties`; compose host ports `SOURCE_API_PORT`, `DB_PORT`, `CAMEL_PORT`, and bind addresses `SOURCE_API_BIND`, `DB_BIND`. PostgreSQL is published on 127.0.0.1 by default.
* **Fix (Docker): every employee sync failed at `SOURCE_GET` with "Structured event write failed".** Camel's first evidence write (`./evidence/payloads`) happens while the stage is still `SOURCE_GET`, and the bind-mounted evidence folder was not writable by the container's non-root user (uid 1000) when the host folder belonged to another uid or to root. `docker-entrypoint.sh` now fixes the folder's ownership/permissions at start, drops to the non-root user, and exits with a clear message if the folder still isn't writable.
* Not yet run against a live Camel runtime or Docker daemon; see DEVSERVER.md known issue 7.

# POC04 presentation-ready release

Original frontend and all runtime integration code unchanged from the preceding POC04 release. Adds version snapshots, offline release-control menu, unsigned-script-free Camel launcher and actual-run comparison report. See POC04_DEMO.md. 28 automated tests passed; live acceptance pending.

# POC04 change management release

Employee XML contract v2 (derived EmployeeCode), compatible destination upgrade, shared batch limit 100. Original operational UI retained. See CHANGE_MANAGEMENT.md. 24 destination/frontend tests passed; live runtime verification remains pending. Earlier release notes below describe the baseline.

# Operational demonstration release

Replaces the earlier manual fault selection release. Restores the original API / Batch / Integration Logs frontend from the uploaded project; adds a new-tab Mailpit link, polling and targeted recovery from terminal log events. Removes the browser fault panel and both runtime fault-control endpoints. The Windows launcher selects actual pending IDs and seeds multiple mock upstream conditions before execution. Existing Camel retry, token reacquisition, acknowledgement, outage guard, idempotency and SMTP paths remain responsible for handling the resulting HTTP responses. Batch report includes the unresolved delivery failure separately from the first failure. Source and destination databases and old evidence are not redistributed or reset. See DEMO_GUIDE.md for authoritative setup, expected behavior and validation limitations.

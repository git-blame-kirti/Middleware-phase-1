# POC04 presentation-ready release

Original frontend and all runtime integration code unchanged from the preceding POC04 release. Adds version snapshots, offline release-control menu, unsigned-script-free Camel launcher and actual-run comparison report. See POC04_DEMO.md. 28 automated tests passed; live acceptance pending.

# POC04 change management release

Employee XML contract v2 (derived EmployeeCode), compatible destination upgrade, shared batch limit 100. Original operational UI retained. See CHANGE_MANAGEMENT.md. 24 destination/frontend tests passed; live runtime verification remains pending. Earlier release notes below describe the baseline.

# Operational demonstration release

Replaces the earlier manual fault selection release. Restores the original API / Batch / Integration Logs frontend from the uploaded project; adds a new-tab Mailpit link, polling and targeted recovery from terminal log events. Removes the browser fault panel and both runtime fault-control endpoints. The Windows launcher selects actual pending IDs and seeds multiple mock upstream conditions before execution. Existing Camel retry, token reacquisition, acknowledgement, outage guard, idempotency and SMTP paths remain responsible for handling the resulting HTTP responses. Batch report includes the unresolved delivery failure separately from the first failure. Source and destination databases and old evidence are not redistributed or reset. See DEMO_GUIDE.md for authoritative setup, expected behavior and validation limitations.

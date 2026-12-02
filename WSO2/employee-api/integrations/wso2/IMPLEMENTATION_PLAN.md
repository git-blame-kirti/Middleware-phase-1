# WSO2 implementation plan

Scope: the four mandatory scenarios in the assignment, using the supplied Camel source/destination contracts and synthetic data. SOAP is outside the agreed implementation scope; it is recorded as not tested, not scored as a pass.

1. Preserve the Camel artifacts. Add an isolated WSO2 Docker Compose stack and console, with separate PostgreSQL, destination SQLite and evidence volumes.
2. Implement employee orchestration as Synapse sequences: OAuth2 source read, native payloadFactory XML mapping, native XSD validation, destination write, readback verification, source acknowledgement.
3. Implement attendance orchestration as Synapse sequences with CSV parsing, row validation, per-row delivery/readback/ack and a 50-record limit. A native Quartz task triggers the same flow. Scheduling is disabled on each runtime start until explicitly enabled.
4. Provide a reusable transport Class mediator for bounded HTTP retry (including socket failures), OAuth2 caching/one refresh after 401, timeouts and per-attempt evidence. This deliberately adds Java maintenance; disclose it in the scorecard. It does not contain employee or attendance mapping/business flow.
5. Provide a reusable operations Class mediator for bounded concurrency, atomic evidence, notification outbox and runtime control. Keep integration work in MI, not the console.
6. Provide v1/v2 employee contract sequences and schemas, baseline capture, release hashes, drain-before-deploy, live version verification and rollback with preserved destination enrichment.
7. Test actual WSO2 MI 4.5.0 locally, existing contracts, retries, recovery, CSV and escaping, change/rollback, scheduling, authentication and console behavior. Package a Windows launcher, test runner, demo instructions, source/build outputs and evidence-based scorecard.

Completion evidence distinguishes actual native runtime tests, static checks and Docker/Windows checks requiring the target environment. Local evaluation is not a production approval; preserve the brief's mentor/GCP decision gate.

# Requirements and comparative evaluation

## Evidence standard

Source requirement: the attached Enterprise Integration Middleware Evaluation brief, four mandatory POCs, eight evaluation criteria and a consistent 1–5 score. Synthetic data and mock APIs are required. The brief reserves production selection for mentor review and GCP validation.

Scores below are **provisional local engineering judgments**, not benchmark results or vendor ratings. WSO2 was executed in a native Linux MI 4.5.0 runtime. The supplied Camel source/tests were reviewed and its regression tests were run where applicable; the Camel runtime was not re-executed in this task. Different evidence strength prevents a defensible final ranking. Repeat identical acceptance scenarios on the laptop and have the mentor confirm scores.

Scale: 1 = unmet/major blocker; 2 = partial with substantial effort; 3 = meets the local scenario with material maintenance or operating limitations; 4 = meets and is supported by repeatable evidence with manageable tradeoffs; 5 = meets comprehensively and has strong usability/operating evidence. “Not tested” is not a 5 or a 0.

## Mandatory scenarios

| Requirement | WSO2 implementation | Inspectable evidence |
|---|---|---|
| POC 1 API read/transform/push | Source OAuth2 → native PayloadFactory XML → XSD Validate → destination OAuth2 → verified readback → source ACK | `wso2-employee.xml`, `wso2-employee-contract.xml`, captured source/outbound/readback |
| POC 2 scheduled extraction/validation/transfer | CSV parser + validation, sequential 50-row page, per-row readback and version ACK, native Quartz task | `wso2-batch.xml`, `wso2-batch-loop.xml`, `wso2-attendance-schedule.xml`, scheduled run report |
| POC 3 exceptions/retries/duplicates/recovery | Predefined 503/401/422 incidents, bounded HTTP/socket retries, conflicts, idempotent replay, dead-letter state, SMTP outbox | Per-attempt events, failed/recovered runs, Mailpit and notification receipts |
| POC 4 maintenance | Capture actual v1, deploy v2 mapping/schema reference, drain, verify, rollback, hashes/diff | `versions/`, `manage.py`, `changes/` reports |

## Provisional scorecard

| Criterion | Camel supplied implementation: provisional score | WSO2 tested implementation: provisional score | Evidence, tradeoff and next check |
|---|---:|---:|---|
| Installation/configuration | 4 | 3 | Camel JBang scripts are small; WSO2 adds MI image/JAR plus an isolated compose stack. WSO2 Compose resolves successfully; Windows/Docker runtime execution remains to verify. |
| API connectivity | 4 | 4 | Both implement REST/OAuth2 and XML payloads. WSO2 source/target authentication and one-time 401 refresh were exercised. SOAP excluded by agreed scope and not tested. |
| Data transformation | 4 | 4 | JSON→XML and CSV→JSON; schema validation, special-character escaping and CSV edge cases tested for WSO2. |
| Error handling/recovery | 4 | 4 | Retry budgets, business-error classification, duplicate/conflict behavior and checkpoint recovery implemented. WSO2 live socket outage and lost-ACK replay checked. Cluster/crash durability remains phase 2. |
| Monitoring/troubleshooting | 3 | 4 | Per-run payloads and events in both designs; WSO2 adds integrated failure/recovery, release evidence and notification receipt views. No production metrics backend or retention service. |
| Security/credentials | 3 | 3 | OAuth2 mock APIs, loopback publication, generated WSO2 local secrets, action/header guards and credential-free event metadata. Enterprise IAM, TLS and managed secret rotation remain untested. |
| Productivity/maintainability | 4 | 3 | Camel uses YAML/FreeMarker; WSO2 uses XML/script plus custom Java transport/operations. WSO2 contract change is one artifact, but Java support remains a maintenance cost. |
| Licensing/extensibility/lock-in | 4 | 3 | Open-source source licensing and extension points exist for both. Synapse XML/tooling and custom Class mediators require migration effort; commercial support/updates need procurement review. No cost quote is assumed. |

Do not sum these into a winner until the same operator has run both stacks on the same laptop with matched scope and repeated measurements. The Camel change demo also varies page size; the shared employee-contract change should be isolated for a fair maintenance-time comparison.

## Recorded observations

- WSO2 employee transport accepts XML safely containing `&`, `<`, `>` and quotation marks; readback was compared against original source strings.
- A fresh 50-record attendance test produced 48 successes, one 422 rejection and one exhausted 503 failure; transient 503 and 401 incidents recovered within that run.
- Targeted recovery completed both pending failures.
- A simulated lost source ACK replayed an existing attendance record as ALREADY_APPLIED and restored the checkpoint.
- A changed source attendance version updated the existing destination identity.
- An unavailable destination produced three transport attempts; restoring it allowed recovery.
- Simultaneous manual requests yielded one accepted run and one explicit 409.
- Real v1→v2→v1 contract deployments were verified against live payloads and readback.
- Notifications were accepted by a running local Mailpit SMTP server.

The machine/runtime-specific run IDs and final test outcomes are retained in `../verification/`, separate from the fresh demo's evidence directory.

## Strengths and limitations

**WSO2 strengths demonstrated:** explicit reusable sequences, native XML mapping/schema validation, built-in scheduling, deployable contract artifacts, support for Java extensions, clear separation between runtime and operator console.

**WSO2 limitations in this implementation:** XML verbosity; mixed JavaScript/Java/XML skill requirements; synchronous custom HTTP policy uses worker time; one runtime and one local lock; local files are not a distributed audit store; a baseline is needed to evaluate a release; hot-deploy introduces a brief drained period.

**Camel strengths in the supplied system:** compact route DSL; direct use of familiar route concepts; broad component architecture; existing operational evidence and versioned templates. **Limitations to remeasure:** dependency/startup ergonomics on the target laptop, production monitoring/security setup and governance for growing route collections.

## Licensing and product boundaries

The MI 4.5.0 community source distribution carries Apache 2.0 licensing; inspect the selected release's LICENSE and third-party notices. WSO2's commercial subscription/update distribution is a separate procurement question. An open-source source license does not establish the terms or cost of every supported binary, connector or commercial update service. Confirm actual distribution, supported patch channel and subscription terms with procurement before GCP/production approval.

Camel is Apache-licensed source software. Costs still include cloud resources, monitoring, engineering and any chosen support vendor. No vendor quote or infrastructure-cost estimate has been invented.

SOAP capability is mentioned in the original brief, but the later scope removed SOAP. It is recorded as **not implemented/not tested** here. No production Oracle Fusion, ServiceNow or Zoho API calls were made.

## Recommendation for the next gate

Shortlist **Camel and WSO2 MI** for the mentor's controlled GCP evaluation if local target-laptop checks pass. Camel is the simpler maintenance baseline for this code-focused team; WSO2 is worth comparing where configuration-driven integration and its tooling/support model are valuable. This is a recommendation to evaluate, not a production selection.

Use matched source datasets and acceptance assertions. Measure setup elapsed time, code/artifact changes, operator steps, error diagnosis time, throughput/p95 latency, worker saturation, persistent outage behavior, restart recovery, supported security updates and actual ongoing cost.

## Primary references consulted

- WSO2 MI 4.5.0 Class mediator: https://mi.docs.wso2.com/en/4.5.0/reference/mediators/class-mediator/
- PayloadFactory: https://mi.docs.wso2.com/en/4.5.0/reference/mediators/payloadfactory-mediator/
- Validate mediator: https://mi.docs.wso2.com/en/4.5.0/reference/mediators/validate-mediator/
- Scheduled tasks: https://mi.docs.wso2.com/en/4.5.0/reference/synapse-properties/scheduled-task-properties/
- Endpoint retry semantics (endpoint suspension counters are not per-message retry budgets): https://mi.docs.wso2.com/en/4.5.0/reference/synapse-properties/endpoint-properties/
- Extension/maintenance guidance: https://mi.docs.wso2.com/en/4.5.0/develop/mi-for-vscode/best-practices/
- MI source and license: https://github.com/wso2/product-integrator-mi/tree/v4.5.0
- Camel source license: https://github.com/apache/camel/blob/main/LICENSE.txt
- Mailpit container documentation: https://mailpit.axllent.org/docs/install/docker/

Documentation informed the design; the implementation's behavior was checked on the downloaded MI 4.5.0 runtime. Upstream examples do not substitute for these tests.

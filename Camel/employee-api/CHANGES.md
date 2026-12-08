# Camel wiring on top of Ajala's hcm-sync-dev (Camel/employee-api)

Copy the `employee-api/` folder here over `Camel/employee-api/` in the branch (same paths). `changes.diff` shows
every line changed against the zip.

## What changed

| File | Change |
| --- | --- |
| `integrations/camel/HcmSyncFlow.java` (new) | The sync: `POST /hcm-sync/flow-a/run`. Paged HCM workers fetch, configurable ID match with match-rate report, column allow-list + forbidden list, dry run by default, update only (no insert/delete), leavers, L1/L2 managers, JSON report in `/app/evidence/hcm`, optional failure mail. Uses Ajala's `hcmWriterDs` bean. |
| `integrations/camel/application-hcm.properties` | HCM login now from Vault (`hcm_user`, `hcm_password`, `hcm_base_url` with safe defaults). New Flow A settings: mode, column map, match, leaver rules, alert switch. |
| `integrations/camel/hcm-sync.camel.yaml` | Comments and the `hcm-check` NOT_CONFIGURED message only. Routes unchanged. |
| `integrations/camel/hcm-fixtures/` (new) | 12 synthetic workers, used while `HCM_API_ENABLED=false`. |
| `docker-compose.hcm-dev.yml` | Runs `HcmSyncFlow.java` too, adds `camel:jackson` and `camel:mail`; HCM_USERNAME/PASSWORD removed; new settings passed through. Name and ports unchanged (camel-hcm-sync, 18080/18081). |
| `.env.hcm-dev.example` | Only the Vault token is secret now; HCM login lines removed. |
| `HCM_SYNC_DEV.md` | Rewritten for the sync: endpoints, behaviour, Vault keys, deploy and test steps. |

## Vault keys for Prasanth (secret/middleware/hcm-dev)

- `hcm_user`: the HCM view-only API account
- `hcm_password`: its password
- `hcm_base_url` (optional): defaults to `https://eijs-test.fa.em2.oraclecloud.com`

## Tested here (not on DEV)

Against local Vault + Postgres with the DEV-like schema and column grants: all of Ajala's checks work; Flow A dry run
writes nothing; `mode=apply` refused while the service is dry-run; apply updates only allowed columns (passwords,
admin flag, national id, DOB unchanged), second apply changes nothing; HCM REST paging with the Vault login against a
mock HCM; wrong password -> FAILED report after one retry; forbidden column in the map stops start-up; failure mail
arrives in Mailpit. Not tested: the `camel run` (JBang) image itself, because it can't download here. It loads the
same two files, so check the container log for "HCM_SYNC flow-a ready" on first start.

## Applying onto the branch (based on hcm-sync-dev tip 22fb7f3)

The branch tip lacks Ajala's newer `hcmWriterDs` bean and `destination-check` route, which are in the zip this wiring was built on, so the five edited files include those too. Simplest and safest: copy the files from `employee-api/` over `Camel/employee-api/` (same relative paths). Or from the repo root, on a clean tip:

    git apply --check against-tip-22fb7f3.diff && git apply against-tip-22fb7f3.diff

(paths in the diff already start with `Camel/employee-api/`; do not add `--directory`).

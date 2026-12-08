# HCM → OneInspira sync (Flow A) — DEV deployment

One Camel runtime (`camel-hcm-sync`) on the DEV server. It reads workers from Oracle HCM and updates matching
employees in OneInspira (`InspiraHRDB-UAT`). **By default it only reports (dry run) and writes nothing.**

## Endpoints

| Endpoint (on the DEV server) | What it does |
| --- | --- |
| `GET  http://127.0.0.1:18080/health` | Camel is up |
| `GET  http://127.0.0.1:18080/hcm-sync/db-check` | Connects as the **read-only** user (Vault) and returns row counts |
| `GET  http://127.0.0.1:18080/hcm-sync/destination-check` | Connects as `mw_hcm_writer` (Vault) and runs a SELECT only |
| `GET  http://127.0.0.1:18080/hcm-sync/hcm-check` | Calls the HCM workers API once with the Vault HCM login; returns status and count only |
| `POST http://127.0.0.1:18080/hcm-sync/flow-a/run` | **The sync.** Dry run unless `?mode=apply` *and* the service runs with `HCM_SYNC_MODE=apply`. Options: `limit=N`, `personNumbers=A,B` |
| `POST http://127.0.0.1:18080/hcm-sync/flow-b/run` | **The comparison report (Flow B).** Read-only: lists where OneInspira and HCM disagree. No parameters, no `mode`, never writes |
| `GET  http://127.0.0.1:18081/observe/metrics` | Prometheus metrics |

## What Flow A does (`integrations/camel/HcmSyncFlow.java`)

1. **Source.** `HCM_API_ENABLED=true`: reads all workers from
   `/hcmRestApi/resources/11.13.18.05/workers?expand=names,emails,workRelationships.assignments.managers`, page by page
   (`hasMore`/`offset`), Basic auth with the login from Vault. Retries I/O errors, 429 and 5xx (1 s, 2 s); a 401 is
   retried once; other 4xx stop the run.
   `HCM_API_ENABLED=false`: uses the synthetic workers in `integrations/camel/hcm-fixtures/` (SYN0001…) so the
   destination wiring can be tested without HCM. On the real DB these will simply be reported as unmatched.
2. **Match.** Each HCM worker is matched to one OneInspira employee: `HCM_MATCH_HCM_FIELD` (PersonNumber /
   AssignmentNumber / WorkEmail) + optional `HCM_MATCH_PREFIX` → `HCM_MATCH_ONEINSPIRA_COLUMN` (employee_id / email).
   Values that occur twice in OneInspira count as unmatched. The report shows `match.ratePercent` and every
   unmatched worker. **Unmatched workers are skipped, never inserted.**
3. **Compare and update.** Only the columns listed in `hcm.map.employees` (application-hcm.properties) are
   compared: `update` = write when different, `report` = list only. Default: names, job title, department, grade,
   base location, L1/L2 manager are `update`; email, date joined, work location are `report`. Passwords, admin/HR
   flags, IDs, DOB, national id, passport, bank and home address columns are refused at start-up.
   Departments, locations and grades are looked up by code and never created.
4. **Leavers.** HCM termination date reached (or assignment status INACTIVE…) → `status` = `HCM_LEAVER_STATUS`
   (`TERMINATED` by default, or `INACTIVE`; one setting, shown as `leaverRule` in every Flow A report),
   `is_active=false`, `termination_date`/`date_of_exit`. Same guards as the HRMS terminated-employees script: a
   termination date in the future is skipped (`leavers.skipped.future_dated`), and anyone who already has a
   `termination_date` in OneInspira is skipped (`leavers.skipped.already_terminated`). Skips show in the report as
   `SKIPPED (reason)` and write nothing. Nothing is deleted. Active OneInspira employees with no HCM
   match are listed only.
5. **Managers.** L1 = HCM line manager (resolved through its assignment number), L2 = L1's L1. Loops and managers
   that cannot be matched are left unchanged and reported.
6. **Report.** Every run writes `/app/evidence/hcm/flow-a-<time>-<id>.json` (and `flow-a-latest.json`) with counts,
   each change as (old, new), warnings and errors. With `HCM_ALERT_ENABLED=true`, failed/partial runs and every
   apply send a mail through `LAB_SMTP_*`.

## What Flow B does (same file)

Read-only reconciliation. It reads `v_employees` and `departments` with the **read-only** login (`mw_reader`, Vault) and
the HCM workers (same source and match rules as Flow A), and writes nothing to any database. The report
`/app/evidence/hcm/flow-b-<time>-<id>.json` (and `flow-b-latest.json`) has counts and one line per difference:
- `matching`, `mismatched` (with `mismatch.first_name|last_name|email|job_title|department|active` counts),
- `missingInHcm` (active in OneInspira, not in HCM) and `missingInOneInspira` (active in HCM, no match),
- `match.matched`, `match.unmatched`, `match.ratePercent`.
A value HCM does not hold is never counted as a difference. Manager differences are not in v_employees; read them in
the Flow A dry run. Failures (and only failures) send the alert mail when `HCM_ALERT_ENABLED=true`.

## Vault keys (secret `secret/middleware/hcm-dev`)

Existing: `host`, `port`, `database`, `reader_user`, `reader_password`, `writer_user`, `writer_password`.
To add for the HCM source: `hcm_user`, `hcm_password` and optionally `hcm_base_url`
(default `https://eijs-test.fa.em2.oraclecloud.com`). Until they exist the service starts normally; `hcm-check`
returns `NOT_CONFIGURED` and Flow A with `HCM_API_ENABLED=true` fails with a clear message.

## Deploy on DEV

```bash
git clone -b hcm-sync-dev https://github.com/git-blame-kirti/Middleware-phase-1.git middleware-hcm-sync
cd middleware-hcm-sync/Camel/employee-api
ss -ltn | grep -E ':1808[01] '            # must print nothing (ports free)
cp .env.hcm-dev.example .env.hcm-dev
nano .env.hcm-dev                          # Vault token only; keep HCM_SYNC_MODE=dry-run
chmod 600 .env.hcm-dev
docker compose -f docker-compose.hcm-dev.yml --env-file .env.hcm-dev up -d --build
docker logs -f camel-hcm-sync              # wait for "HCM_SYNC flow-a ready" and "started"
```

## Test on DEV (in this order)

```bash
curl -s http://127.0.0.1:18080/health
curl -s http://127.0.0.1:18080/hcm-sync/db-check            # mw_reader, InspiraHRDB-UAT, counts
curl -s http://127.0.0.1:18080/hcm-sync/destination-check   # mw_hcm_writer
curl -s -X POST http://127.0.0.1:18080/hcm-sync/flow-a/run  # dry run on sample workers: expect SUCCESS, 0 matched
# after Prasanth adds hcm_user / hcm_password to Vault: set HCM_API_ENABLED=true in .env.hcm-dev, then
docker compose -f docker-compose.hcm-dev.yml --env-file .env.hcm-dev up -d
curl -s http://127.0.0.1:18080/hcm-sync/hcm-check           # hcm_http 200
curl -s -X POST "http://127.0.0.1:18080/hcm-sync/flow-a/run?limit=20"   # dry run on real HCM data
curl -s -X POST  http://127.0.0.1:18080/hcm-sync/flow-a/run             # full dry run: read match.ratePercent
curl -s -X POST  http://127.0.0.1:18080/hcm-sync/flow-b/run             # comparison report (read-only)
docker exec camel-hcm-sync cat /app/evidence/hcm/flow-b-latest.json | less
docker exec camel-hcm-sync cat /app/evidence/hcm/flow-a-latest.json | less
```

If the match rate is low, change `HCM_MATCH_*` (for example `HCM_MATCH_PREFIX=IEIPL`), restart, and dry-run again.
Writing (`HCM_SYNC_MODE=apply` + `?mode=apply`) only after the team has reviewed a dry-run report.

## Isolation from the Phase 1 stack

Separate compose file and project (`camel-hcm-sync`), own container, image and volumes; ports 18080/18081 on
127.0.0.1 only; joins `oneinspira-prod` to reach `vault-server` and `postgres-prod`; 1 GB memory, 512 MB heap.

## Update / stop

```bash
git pull && docker compose -f docker-compose.hcm-dev.yml --env-file .env.hcm-dev up -d --build
docker compose -f docker-compose.hcm-dev.yml --env-file .env.hcm-dev down      # this container only
```

## Troubleshooting

- `db-check`/`destination-check` → `ERROR`: `docker logs camel-hcm-sync | grep HCM_SYNC`.
- Start-up stops with a Vault error: check `VAULT_TOKEN` in `.env.hcm-dev`.
- Start-up stops with `hcm.map.employees: column '…' cannot be mapped`: a forbidden or unknown column was added.
- Flow A `FAILED` with `HCM HTTP 401`: wrong `hcm_user`/`hcm_password` in Vault; `403`: account lacks workers API access.
- Flow A or B `409`: a run is already in progress (only one run at a time).

# HCM → OneInspira sync (Flow A) — DEV deployment

Step 1 of the HCM → OneInspira middleware: a Camel runtime on the DEV server that proves the connections work.
**It writes nothing to any database.** The sync itself (dry run first, then writes) is added after the field
mapping is approved.

## What it does now

| Endpoint (on the DEV server) | What it checks |
| --- | --- |
| `http://127.0.0.1:18080/health` | Camel is up |
| `http://127.0.0.1:18080/hcm-sync/db-check` | Reads the DB credentials from Vault and connects to `InspiraHRDB-UAT` as the **read-only** user; returns the user, DB name and row counts |
| `http://127.0.0.1:18080/hcm-sync/hcm-check` | Calls the Oracle HCM `workers` API once (1 record, `PersonNumber` only); returns only the HTTP status and a count. Shows `NOT_CONFIGURED` until the HCM user is set |
| `http://127.0.0.1:18081/observe/metrics` | Prometheus metrics (messages, failures, processing time). Inside the network: `camel-hcm-sync:9876/observe/metrics` |

## Isolation from the Phase 1 stack

- Separate compose file (`docker-compose.hcm-dev.yml`), project name `camel-hcm-sync`, container `camel-hcm-sync`,
  image `camel-hcm-sync:dev`, its own volumes. The Phase 1 containers (`camel-runtime`, `employee-api`, …) are not touched.
- Host ports **18080** (HTTP) and **18081** (metrics), bound to 127.0.0.1 only.
- Joins the existing `oneinspira-prod` network to reach `vault-server` and `postgres-prod` by name.
- Memory capped at 1 GB (`mem_limit`), Java heap 512 MB.

## Deploy on DEV

```bash
git clone -b hcm-sync-dev https://github.com/git-blame-kirti/Middleware-phase-1.git middleware-hcm-sync
cd middleware-hcm-sync/Camel/employee-api
ss -ltn | grep -E ':1808[01] '            # must print nothing (ports free)
cp .env.hcm-dev.example .env.hcm-dev
nano .env.hcm-dev                          # VAULT_TOKEN=... ; HCM_USERNAME/HCM_PASSWORD when available
chmod 600 .env.hcm-dev
docker compose -f docker-compose.hcm-dev.yml --env-file .env.hcm-dev up -d --build
docker logs -f camel-hcm-sync              # first start downloads Camel jars (a few minutes); wait for "Started"
```

## Verify

```bash
curl -s http://127.0.0.1:18080/health
curl -s http://127.0.0.1:18080/hcm-sync/db-check
curl -s http://127.0.0.1:18080/hcm-sync/hcm-check
curl -s http://127.0.0.1:18081/observe/metrics | head -20
```

Expected `db-check`: `{"db_user":"mw_reader","db_name":"InspiraHRDB-UAT","employees":…,"departments":…,"grades":…,"locations":…}`.

## Update / stop

```bash
git pull && docker compose -f docker-compose.hcm-dev.yml --env-file .env.hcm-dev up -d --build   # update
docker compose -f docker-compose.hcm-dev.yml --env-file .env.hcm-dev down                         # stop and remove this container only
```

## Secrets

- DB host, port, name and users/passwords come from Vault (`secret/middleware/hcm-dev`) at start-up. None are stored in the repo.
- The Vault token and the HCM user live only in `.env.hcm-dev` on the server (git-ignored, `chmod 600`).

## Troubleshooting

- `db-check` returns `ERROR`: `docker logs camel-hcm-sync | grep HCM_SYNC` shows the exception class and message.
- Container restarts at start-up with a Vault error: check `VAULT_TOKEN` in `.env.hcm-dev` (95 characters, `hvs.…`).
- `hcm-check` returns `hcm_http: 401`: wrong HCM user/password; `403`: the user lacks access to the workers API.

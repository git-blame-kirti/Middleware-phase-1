> Current operational demo: see `DEMO_GUIDE.md` in the project root. Use `start-demo.cmd` for the seeded demonstration. The older instructions below are historical; do not reset the existing database.

# Integration Evaluation Console — Step 02A
Local-only, synthetic-data UI. Place this `frontend` directory alongside the existing `main.py`. No Node/npm installation required. Uses the existing FastAPI, Uvicorn and httpx dependencies.

From the inner `employee-api` directory, with your existing virtual environment active and source running:

```powershell
cd .\frontend
python -m uvicorn console:app --host 127.0.0.1 --port 5173
```

Open http://127.0.0.1:5173. Select an employee and fetch the CSV preview. The proxy uses real HTTP requests; all sample credentials are confined to Python. No middleware is implemented here. Until Camel exposes the planned API, its health is unavailable and integration actions remain disabled. The destination may be started separately using the Step 02 ZIP. No writes to source or destination occur via the UI itself.

## Planned Camel contract (not yet implemented)
- GET `/health` returns `{"status":"UP"}` when ready.
- POST `/integrations/employees/{employee_id}/sync` accepts an empty JSON object and returns an actual execution outcome.
- POST `/integrations/attendance/run` accepts an empty JSON object and returns an actual batch result. The scheduler will call the same Camel route independently. For long jobs, the contract may be adapted to asynchronous execution and polling.

The console defaults to `http://127.0.0.1:8080` for Camel, `:8000` for source, `:9083` for destination. Override `LAB_CAMEL_URL`, `LAB_SOURCE_URL`, `LAB_TARGET_URL` as needed. Source/target synthetic credentials can be overridden via `LAB_SOURCE_CLIENT_ID`, `LAB_SOURCE_CLIENT_SECRET`, `LAB_TARGET_CLIENT_ID`, `LAB_TARGET_CLIENT_SECRET`.

Do not expose this console outside loopback. No production credentials or data. This is not an authenticated production management portal. The UI times include token acquisition and proxy/network overhead. A successful HTTP response alone is not proof of successful synchronization; verify destination readback and Camel logs. A timeout does not imply a transaction failed; inspect logs before repeating.

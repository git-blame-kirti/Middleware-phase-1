> Current operational demo: see `DEMO_GUIDE.md` in the project root. Use `start-demo.cmd` for the seeded demonstration. The older instructions below are historical; do not reset the existing database.

# Synthetic destination registry — Camel evaluation

Extract the destination directory into the inner employee-api project directory.
Reuse the existing Python environment (FastAPI, Uvicorn, PyJWT, python-multipart, Pydantic v2, pytest, httpx).
Run from destination: `python -m pytest -q tests` then `python -m uvicorn target_api:app --host 127.0.0.1 --port 9083`.

The registry accepts employee XML and attendance JSON. SQLite persists accepted records independently; identical replays return 200, conflicting replays return 409. The attendance endpoint validates time and hours consistency; invalid JSON records return 422. Tests use temporary databases. No employee foreign key is enforced in attendance, since the reporting feed is independently evaluated.

Local synthetic credentials only. Set LAB_TARGET_CLIENT_ID, LAB_TARGET_CLIENT_SECRET, LAB_TARGET_JWT_SECRET, LAB_TARGET_DB to override defaults; never use corporate credentials. Do not expose this service beyond loopback. SOAP is not included yet. This is not a production identity provider or production service.

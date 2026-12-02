"""
Test setup. Tests run against a SEPARATE database called hr_test (created automatically, wiped on every run),
so they can never touch your real data in hr_db. Needs the Postgres container to be running.
"""
import os
import pathlib
import sys

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEST_DB = "hr_test"
_base = make_url(os.getenv("DATABASE_URL", "postgresql+psycopg2://hr_user:hr_pass@localhost:5433/hr_db"))


def _prepare_test_database() -> str:
    admin = create_engine(_base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": TEST_DB}).scalar():
            c.execute(text(f"CREATE DATABASE {TEST_DB} ENCODING 'UTF8' TEMPLATE template0"))
    admin.dispose()
    url = _base.set(database=TEST_DB)
    eng = create_engine(url)
    with eng.begin() as c:
        c.exec_driver_sql("DROP SCHEMA public CASCADE")
        c.exec_driver_sql("CREATE SCHEMA public")
        c.exec_driver_sql((ROOT / "init.sql").read_text(encoding="utf-8"))
    eng.dispose()
    return url.render_as_string(hide_password=False)


os.environ["DATABASE_URL"] = _prepare_test_database()  # must happen BEFORE utils is imported


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from main import app

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture(autouse=True)
def clean_tables():
    import utils

    with utils.engine.begin() as c:
        c.execute(text("TRUNCATE attendance_logs, employees, departments RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
def token(client):
    r = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": "mweval", "client_secret": "secret"})
    assert r.status_code == 200
    return r.json()["access_token"]


@pytest.fixture
def H(token):
    """Headers every protected call needs."""
    return {"Authorization": f"Bearer {token}", "X-Username": "tester"}


@pytest.fixture
def dept(client, H):
    return client.post("/departments", json={"name": "Engineering"}, headers=H).json()["data"]


@pytest.fixture
def emp(client, H, dept):
    body = {"full_name": "Asha Rao", "email": "asha.rao@mockcorp.example", "department_id": dept["id"], "designation": "Engineer"}
    return client.post("/employees", json=body, headers=H).json()["data"]

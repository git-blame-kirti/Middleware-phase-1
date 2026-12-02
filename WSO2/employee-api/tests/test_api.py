"""One test per behaviour. The comment on each says which status code it proves."""
import pytest
from sqlalchemy import create_engine

import utils


def emp_body(dept_id, **over):
    body = {"full_name": "Ravi Kumar", "email": "ravi.kumar@mockcorp.example", "department_id": dept_id, "designation": "Analyst"}
    body.update(over)
    return body


# ---------------------------------------------------------------- health + OAuth token
def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["database"] == "UP"


def test_token_ok_has_standard_oauth_shape(client):
    r = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": "mweval", "client_secret": "secret"})
    body = r.json()
    assert r.status_code == 200 and body["token_type"] == "Bearer" and body["expires_in"] > 0 and body["access_token"]


def test_token_wrong_secret_401(client):
    r = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": "mweval", "client_secret": "nope"})
    assert r.status_code == 401 and r.json()["error"] == "UNAUTHORIZED"


def test_token_wrong_grant_type_400(client):
    r = client.post("/oauth/token", data={"grant_type": "password", "client_id": "mweval", "client_secret": "secret"})
    assert r.status_code == 400


def test_token_missing_fields_400(client):
    assert client.post("/oauth/token", data={"grant_type": "client_credentials"}).status_code == 400


# ---------------------------------------------------------------- auth on every API: token (401) then username (400)
def test_no_token_401(client):
    r = client.get("/employees")
    assert r.status_code == 401 and r.json()["status"] == "error"


def test_garbage_token_401(client):
    assert client.get("/employees", headers={"Authorization": "Bearer abc", "X-Username": "tester"}).status_code == 401


def test_expired_token_401(client):
    token, _ = utils.create_access_token("mweval", ttl_seconds=-5)
    r = client.get("/employees", headers={"Authorization": f"Bearer {token}", "X-Username": "tester"})
    assert r.status_code == 401 and "expired" in r.json()["message"]


def test_missing_username_400(client, token):
    r = client.get("/employees", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 400 and "X-Username" in r.json()["message"]


def test_bad_username_400(client, token):
    assert client.get("/employees", headers={"Authorization": f"Bearer {token}", "X-Username": "a b!"}).status_code == 400


def test_username_is_echoed_in_response(client, H):
    assert client.get("/departments", headers=H).json()["username"] == "tester"


# ---------------------------------------------------------------- departments
def test_create_department_201(client, H):
    r = client.post("/departments", json={"name": "Finance"}, headers=H)
    assert r.status_code == 201 and r.json()["data"]["name"] == "Finance"


def test_duplicate_department_409(client, H, dept):
    r = client.post("/departments", json={"name": "Engineering"}, headers=H)
    assert r.status_code == 409 and r.json()["error"] == "CONFLICT"


def test_blank_department_400(client, H):
    assert client.post("/departments", json={"name": "   "}, headers=H).status_code == 400


# ---------------------------------------------------------------- employees: create / read
def test_create_employee_201_defaults(client, H, dept):
    r = client.post("/employees", json=emp_body(dept["id"], email="  RAVI.Kumar@MockCorp.example "), headers=H)
    d = r.json()["data"]
    assert r.status_code == 201
    assert d["email"] == "ravi.kumar@mockcorp.example"  # trimmed and lower-cased
    assert d["sync_status"] == "PENDING" and d["status"] == "ACTIVE" and d["department_name"] == "Engineering"


def test_duplicate_email_409(client, H, dept, emp):
    r = client.post("/employees", json=emp_body(dept["id"], email=emp["email"]), headers=H)
    assert r.status_code == 409 and "email" in r.json()["message"]


def test_malformed_email_400_with_details(client, H, dept):
    r = client.post("/employees", json=emp_body(dept["id"], email="not-an-email"), headers=H)
    assert r.status_code == 400 and r.json()["details"][0]["field"] == "email"


def test_missing_full_name_400(client, H, dept):
    body = emp_body(dept["id"])
    del body["full_name"]
    assert client.post("/employees", json=body, headers=H).status_code == 400


def test_invalid_status_400(client, H, dept):
    assert client.post("/employees", json=emp_body(dept["id"], status="RETIRED"), headers=H).status_code == 400


def test_unknown_department_400(client, H):
    r = client.post("/employees", json=emp_body(999), headers=H)
    assert r.status_code == 400 and "does not exist" in r.json()["message"]


def test_get_one_employee_200(client, H, emp):
    assert client.get(f"/employees/{emp['id']}", headers=H).json()["data"]["email"] == emp["email"]


def test_get_missing_employee_404(client, H):
    r = client.get("/employees/424242", headers=H)
    assert r.status_code == 404 and r.json()["error"] == "NOT_FOUND"


def test_non_numeric_id_400(client, H):
    assert client.get("/employees/abc", headers=H).status_code == 400


def test_unknown_url_404(client, H):
    assert client.get("/nothing-here", headers=H).status_code == 404


# ---------------------------------------------------------------- employees: list (paging + filters)
@pytest.fixture
def many(client, H, dept):
    for i in range(7):
        client.post("/employees", json=emp_body(dept["id"], email=f"p{i}@mockcorp.example"), headers=H)
    first = client.get("/employees?limit=1", headers=H).json()["data"]["items"][0]["id"]
    client.patch(f"/employees/{first}", json={"sync_status": "SYNCED"}, headers=H)


def test_list_paging(client, H, many):
    d = client.get("/employees?limit=3&offset=0", headers=H).json()["data"]
    assert len(d["items"]) == 3 and d["total"] == 7 and d["limit"] == 3
    d2 = client.get("/employees?limit=3&offset=6", headers=H).json()["data"]
    assert len(d2["items"]) == 1


def test_list_filter_sync_status(client, H, many):
    d = client.get("/employees?sync_status=PENDING", headers=H).json()["data"]
    assert d["total"] == 6 and all(i["sync_status"] == "PENDING" for i in d["items"])


def test_list_bad_filter_400(client, H, many):
    assert client.get("/employees?sync_status=DONE", headers=H).status_code == 400


@pytest.mark.parametrize("q", ["limit=0", "limit=501", "offset=-1"])
def test_list_bad_paging_400(client, H, q):
    assert client.get(f"/employees?{q}", headers=H).status_code == 400


# ---------------------------------------------------------------- PATCH (partial) and PUT (full)
def test_patch_sync_status_persists(client, H, emp):
    r = client.patch(f"/employees/{emp['id']}", json={"sync_status": "SYNCED"}, headers=H)
    assert r.status_code == 200 and r.json()["data"]["sync_status"] == "SYNCED"
    assert client.get(f"/employees/{emp['id']}", headers=H).json()["data"]["sync_status"] == "SYNCED"


def test_patch_changes_only_what_is_sent(client, H, emp):
    r = client.patch(f"/employees/{emp['id']}", json={"designation": "Lead"}, headers=H).json()["data"]
    assert r["designation"] == "Lead" and r["full_name"] == emp["full_name"] and r["email"] == emp["email"]


def test_patch_empty_body_400(client, H, emp):
    assert client.patch(f"/employees/{emp['id']}", json={}, headers=H).status_code == 400


def test_patch_missing_employee_404(client, H):
    assert client.patch("/employees/999", json={"status": "INACTIVE"}, headers=H).status_code == 404


def test_patch_invalid_value_400(client, H, emp):
    assert client.patch(f"/employees/{emp['id']}", json={"sync_status": "DONE"}, headers=H).status_code == 400


def test_patch_email_clash_409(client, H, dept, emp):
    other = client.post("/employees", json=emp_body(dept["id"]), headers=H).json()["data"]
    r = client.patch(f"/employees/{other['id']}", json={"email": emp["email"]}, headers=H)
    assert r.status_code == 409


def test_put_replaces_everything(client, H, dept, emp):
    body = emp_body(dept["id"], full_name="New Name", email="new@mockcorp.example", status="ON_LEAVE", sync_status="FAILED")
    r = client.put(f"/employees/{emp['id']}", json=body, headers=H)
    d = r.json()["data"]
    assert r.status_code == 200 and d["full_name"] == "New Name" and d["status"] == "ON_LEAVE" and d["sync_status"] == "FAILED"


def test_put_needs_every_field_400(client, H, dept, emp):
    r = client.put(f"/employees/{emp['id']}", json=emp_body(dept["id"]), headers=H)  # sync_status missing
    assert r.status_code == 400


def test_put_missing_employee_404(client, H, dept):
    body = emp_body(dept["id"], sync_status="PENDING")
    assert client.put("/employees/999", json=body, headers=H).status_code == 404


# ---------------------------------------------------------------- attendance (the 409 "same login/logout" cases)
def att(emp_id, **over):
    body = {"employee_id": emp_id, "work_date": "2026-11-20", "login_time": "09:00:00", "logout_time": "17:30:00"}
    body.update(over)
    return body


def test_attendance_create_201(client, H, emp):
    r = client.post("/attendance", json=att(emp["id"]), headers=H)
    assert r.status_code == 201 and r.json()["data"]["email"] == emp["email"]


def test_attendance_same_day_twice_409(client, H, emp):
    client.post("/attendance", json=att(emp["id"]), headers=H)
    r = client.post("/attendance", json=att(emp["id"], login_time="10:00:00"), headers=H)
    assert r.status_code == 409 and "already recorded" in r.json()["message"]


def test_attendance_same_login_and_logout_409(client, H, emp):
    r = client.post("/attendance", json=att(emp["id"], logout_time="09:00:00"), headers=H)
    assert r.status_code == 409 and "identical" in r.json()["message"]


def test_attendance_logout_before_login_400(client, H, emp):
    assert client.post("/attendance", json=att(emp["id"], logout_time="08:00:00"), headers=H).status_code == 400


def test_attendance_unknown_employee_400(client, H):
    assert client.post("/attendance", json=att(999), headers=H).status_code == 400


def test_attendance_bad_time_400(client, H, emp):
    assert client.post("/attendance", json=att(emp["id"], login_time="25:99"), headers=H).status_code == 400


def test_attendance_list_and_filter(client, H, emp):
    client.post("/attendance", json=att(emp["id"]), headers=H)
    d = client.get(f"/attendance?employee_id={emp['id']}&work_date=2026-11-20", headers=H).json()["data"]
    assert d["total"] == 1


def test_attendance_csv_export(client, H, emp):
    client.post("/attendance", json=att(emp["id"]), headers=H)
    r = client.get("/attendance/export.csv", headers=H)
    lines = r.text.strip().splitlines()
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert lines[0].startswith("attendance_id,employee_id,email") and lines[1].endswith(",8.5")


def test_csv_export_requires_auth(client):
    assert client.get("/attendance/export.csv").status_code == 401


# ---------------------------------------------------------------- 500: our fault, never a raw traceback
def test_unexpected_bug_gives_clean_500(client, H, monkeypatch):
    def boom():
        raise RuntimeError("simulated bug")

    monkeypatch.setattr(utils, "list_departments", boom)
    r = client.get("/departments", headers=H)
    body = r.json()
    assert r.status_code == 500 and body["error"] == "INTERNAL_SERVER_ERROR"
    assert "simulated bug" not in r.text and "Traceback" not in r.text  # internals are never leaked


def test_database_down_gives_500_and_health_503(client, H, monkeypatch):
    dead = create_engine("postgresql+psycopg2://x:y@localhost:1/none", connect_args={"connect_timeout": 1})
    monkeypatch.setattr(utils, "engine", dead)
    r = client.get("/departments", headers=H)
    assert r.status_code == 500 and "unavailable" in r.json()["message"]
    assert client.get("/health").status_code == 503

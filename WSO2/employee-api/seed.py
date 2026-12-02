"""
Seed the Employee API database with SYNTHETIC data (nothing real).

  python seed.py --reset                  # wipe the 3 tables and load fresh data (seed 42)
  python seed.py --reset --employees 500  # more rows
  python seed.py --no-batch-file          # skip writing the batch CSV

Creates:
  - 6 departments
  - N employees (default 200). The first 10 are SYNCED, the rest PENDING, so the middleware has work to do
  - attendance for the first 60 employees over the last 20 weekdays
  - batch/in/employees_batch.csv  : 300 rows, ~8% deliberately invalid
  - data/employees_batch_answer_key.txt : which rows are bad and the HTTP code the API should give

Same --seed => same data, so Camel and WSO2 are tested on identical input.
"""
import argparse
import csv
import random
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from faker import Faker
from sqlalchemy import text

import utils  # reuses the same engine / DATABASE_URL as the API

ROOT = Path(__file__).resolve().parent
DEPARTMENTS = ["Engineering", "Finance", "Human Resources", "Operations", "Sales", "Customer Support"]
DESIGNATIONS = ["Associate", "Analyst", "Senior Analyst", "Engineer", "Senior Engineer", "Team Lead", "Manager"]
EMAIL_DOMAIN = "mockcorp.example"  # reserved example domain: can never be a real mailbox


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def make_employees(count: int, fake: Faker, rnd: random.Random, *, all_pending: bool = False):
    rows = []
    for i in range(1, count + 1):
        first, last = fake.first_name(), fake.last_name()
        rows.append(
            {
                "full_name": f"{first} {last}",
                "email": f"{slug(first)}.{slug(last)}{i}@{EMAIL_DOMAIN}",
                "department_id": rnd.randint(1, len(DEPARTMENTS)),
                "designation": rnd.choice(DESIGNATIONS),
                "status": rnd.choices(["ACTIVE", "ON_LEAVE", "INACTIVE"], weights=[88, 6, 6])[0],
                "sync_status": "SYNCED" if i <= 10 and not all_pending else "PENDING",
            }
        )
    return rows


def make_attendance(employee_count: int, rnd: random.Random):
    days, d = [], date.today()
    while len(days) < 20:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    rows = []
    for emp_id in range(1, min(60, employee_count) + 1):
        for day in days:
            login = datetime.combine(day, datetime.min.time()) + timedelta(hours=8, minutes=rnd.randint(30, 150))
            logout = login + timedelta(hours=7, minutes=rnd.randint(30, 180))
            rows.append(
                {"employee_id": emp_id, "work_date": day, "login_time": login.time(), "logout_time": logout.time()}
            )
    return rows


def write_batch_file(existing_emails: list, fake: Faker, rnd: random.Random, out_dir: Path, total: int = 300):
    """Rows for a middleware batch test. Bad rows carry the HTTP code the Employee API should return for them."""
    kinds = ["missing_full_name", "malformed_email", "unknown_department", "invalid_status", "duplicate_email"]
    expected = {"missing_full_name": 400, "malformed_email": 400, "unknown_department": 400,
                "invalid_status": 400, "duplicate_email": 409}
    rows, key = [], []
    bad_positions = set(rnd.sample(range(1, total + 1), k=int(total * 0.08)))
    bad_i = 0
    for n in range(1, total + 1):
        first, last = fake.first_name(), fake.last_name()
        row = {
            "full_name": f"{first} {last}",
            "email": f"{slug(first)}.{slug(last)}.b{n}@{EMAIL_DOMAIN}",
            "department_id": rnd.randint(1, len(DEPARTMENTS)),
            "designation": rnd.choice(DESIGNATIONS),
            "status": "ACTIVE",
        }
        if n in bad_positions:
            kind = kinds[bad_i % len(kinds)]
            bad_i += 1
            if kind == "missing_full_name":
                row["full_name"] = ""
            elif kind == "malformed_email":
                row["email"] = f"{slug(first)}.{slug(last)}.at.mockcorp"
            elif kind == "unknown_department":
                row["department_id"] = 999
            elif kind == "invalid_status":
                row["status"] = "RETIRED"
            elif kind == "duplicate_email":
                row["email"] = rnd.choice(existing_emails)
            key.append((n, kind, expected[kind]))
        rows.append(row)

    (out_dir / "batch" / "in").mkdir(parents=True, exist_ok=True)
    with (out_dir / "batch" / "in" / "employees_batch.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    (out_dir / "data").mkdir(exist_ok=True)
    (out_dir / "data" / "employees_batch_answer_key.txt").write_text(
        f"{len(key)} bad rows out of {total}. Row numbers are data rows (header excluded, first data row = 1).\n"
        "Run against a freshly seeded database. Expected HTTP code when POSTed to /employees:\n"
        + "\n".join(f"row {n}: {kind} -> {code}" for n, kind, code in key)
        + "\n",
        encoding="utf-8",
    )
    return total, len(key)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="wipe all three tables first")
    ap.add_argument("--employees", type=int, default=200)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-batch-file", action="store_true")
    ap.add_argument("--all-pending", action="store_true", help="Seed every employee as PENDING until destination delivery is verified")
    args = ap.parse_args()

    Faker.seed(args.seed)
    fake = Faker("en_IN")
    rnd = random.Random(args.seed)

    with utils.engine.begin() as conn:
        existing = conn.execute(text("SELECT COUNT(*) FROM employees")).scalar_one()
        if existing and not args.reset:
            raise SystemExit(f"Database already has {existing} employees. Use --reset to wipe and reload.")
        if args.reset:
            conn.execute(text("TRUNCATE attendance_logs, employees, departments RESTART IDENTITY CASCADE"))

        conn.execute(text("INSERT INTO departments (name) VALUES (:name)"), [{"name": n} for n in DEPARTMENTS])
        employees = make_employees(args.employees, fake, rnd, all_pending=args.all_pending)
        conn.execute(
            text(
                "INSERT INTO employees (full_name, email, department_id, designation, status, sync_status) "
                "VALUES (:full_name, :email, :department_id, :designation, :status, :sync_status)"
            ),
            employees,
        )
        attendance = make_attendance(args.employees, rnd)
        conn.execute(
            text(
                "INSERT INTO attendance_logs (employee_id, work_date, login_time, logout_time) "
                "VALUES (:employee_id, :work_date, :login_time, :logout_time)"
            ),
            attendance,
        )

    synced = sum(e["sync_status"] == "SYNCED" for e in employees)
    print(f"departments: {len(DEPARTMENTS)}  employees: {len(employees)} ({synced} SYNCED, {len(employees)-synced} PENDING)  attendance rows: {len(attendance)}")
    if not args.no_batch_file:
        total, bad = write_batch_file([e["email"] for e in employees], fake, rnd, ROOT)
        print(f"batch/in/employees_batch.csv: {total} rows, {bad} deliberately bad (see data/employees_batch_answer_key.txt)")


if __name__ == "__main__":
    main()

-- Employee API (mock source system) - database schema. All data is synthetic.
-- Runs automatically the first time the Postgres container starts
-- (mounted into /docker-entrypoint-initdb.d). To re-run by hand:
--   docker exec -i employee-db psql -U hr_user -d hr_db < init.sql   (only on an empty database)

CREATE TABLE departments (
    id          SERIAL       PRIMARY KEY,
    name        VARCHAR(100) NOT NULL UNIQUE,                      -- constraint departments_name_key
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE employees (
    id             SERIAL       PRIMARY KEY,
    full_name      VARCHAR(150) NOT NULL,
    email          VARCHAR(254) NOT NULL UNIQUE,                   -- constraint employees_email_key
    department_id  INTEGER      NOT NULL REFERENCES departments(id),
    designation    VARCHAR(100) NOT NULL,
    status         VARCHAR(20)  NOT NULL DEFAULT 'ACTIVE'
                   CHECK (status IN ('ACTIVE', 'INACTIVE', 'ON_LEAVE')),
    -- Used by the middleware: PENDING = not yet delivered, SYNCED = delivered, FAILED = gave up after retries
    sync_status    VARCHAR(20)  NOT NULL DEFAULT 'PENDING'
                   CHECK (sync_status IN ('PENDING', 'SYNCED', 'FAILED')),
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX idx_employees_sync_status ON employees (sync_status);
CREATE INDEX idx_employees_department  ON employees (department_id);

CREATE TABLE attendance_logs (
    id           SERIAL      PRIMARY KEY,
    employee_id  INTEGER     NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    work_date    DATE        NOT NULL,
    login_time   TIME        NOT NULL,
    logout_time  TIME        NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_attendance_emp_day     UNIQUE (employee_id, work_date),   -- one record per person per day
    CONSTRAINT chk_logout_not_before_login CHECK (logout_time >= login_time)
);
CREATE INDEX idx_attendance_date ON attendance_logs (work_date);

-- Idempotent migration. Run once against the existing source DB, before restarting APIs.
BEGIN;
ALTER TABLE attendance_logs ADD COLUMN IF NOT EXISTS sync_version bigint NOT NULL DEFAULT 1;
ALTER TABLE attendance_logs ADD COLUMN IF NOT EXISTS acked_version bigint NOT NULL DEFAULT 0;
ALTER TABLE attendance_logs ADD COLUMN IF NOT EXISTS last_sync_attempt timestamptz;
CREATE INDEX IF NOT EXISTS idx_attendance_pending ON attendance_logs (last_sync_attempt NULLS FIRST, id) WHERE sync_version > acked_version;
CREATE OR REPLACE FUNCTION attendance_sync_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF ROW(NEW.employee_id,NEW.work_date,NEW.login_time,NEW.logout_time) IS DISTINCT FROM ROW(OLD.employee_id,OLD.work_date,OLD.login_time,OLD.logout_time) THEN
    NEW.sync_version := OLD.sync_version + 1;
    NEW.last_sync_attempt := NULL;
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS attendance_sync_change ON attendance_logs;
CREATE TRIGGER attendance_sync_change BEFORE UPDATE OF employee_id,work_date,login_time,logout_time ON attendance_logs FOR EACH ROW EXECUTE FUNCTION attendance_sync_change();
-- Email is part of the exported attendance contract; its changes also invalidate the checkpoint.
CREATE OR REPLACE FUNCTION attendance_email_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.email IS DISTINCT FROM OLD.email THEN
    UPDATE attendance_logs SET sync_version=sync_version+1,last_sync_attempt=NULL WHERE employee_id=NEW.id;
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS attendance_email_change ON employees;
CREATE TRIGGER attendance_email_change AFTER UPDATE OF email ON employees FOR EACH ROW EXECUTE FUNCTION attendance_email_change();
COMMIT;

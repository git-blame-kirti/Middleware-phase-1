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

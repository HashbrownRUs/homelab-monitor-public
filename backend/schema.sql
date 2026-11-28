BEGIN;

-- Apply Auckland time to new sessions while preserving stored instants.
-- Run this schema as the database owner or a superuser.
DO $$
BEGIN
    EXECUTE format('ALTER DATABASE %I SET TimeZone TO %L',
                   current_database(), 'Pacific/Auckland');
END;
$$;

CREATE TABLE IF NOT EXISTS monitoring_runs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    recorded_at TIMESTAMPTZ NOT NULL,
    successful_devices INTEGER NOT NULL CHECK (successful_devices >= 0)
);

CREATE TABLE IF NOT EXISTS monitoring_devices (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES monitoring_runs (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    ok BOOLEAN NOT NULL,
    resources JSONB NOT NULL,
    coverage JSONB NOT NULL,
    capabilities JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS monitoring_checks (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    device_id BIGINT NOT NULL REFERENCES monitoring_devices (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    status TEXT NOT NULL,
    ok BOOLEAN,
    details TEXT NOT NULL,
    resource BOOLEAN NOT NULL
);

CREATE INDEX IF NOT EXISTS monitoring_runs_recorded_at_idx
    ON monitoring_runs (recorded_at);
CREATE INDEX IF NOT EXISTS monitoring_devices_run_id_idx
    ON monitoring_devices (run_id);
CREATE INDEX IF NOT EXISTS monitoring_devices_name_run_id_idx
    ON monitoring_devices (name, run_id);
CREATE INDEX IF NOT EXISTS monitoring_checks_device_id_name_idx
    ON monitoring_checks (device_id, name);

-- Upgrade existing installations and backfill counts from their device rows.
ALTER TABLE monitoring_runs
    ADD COLUMN IF NOT EXISTS successful_devices INTEGER CHECK (successful_devices >= 0);

UPDATE monitoring_runs AS run
SET successful_devices = (
    SELECT COUNT(*)
    FROM monitoring_devices AS device
    WHERE device.run_id = run.id AND device.ok
)
WHERE run.successful_devices IS NULL;

ALTER TABLE monitoring_runs ALTER COLUMN successful_devices SET NOT NULL;

COMMIT;

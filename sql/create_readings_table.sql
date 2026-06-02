-- ============================================================
-- Smart Grid Readings Table
-- Project: CLD-001 | Author: Ella
-- Run this against your PostgreSQL database before starting
-- the simulator with output_file mode.
-- ============================================================

CREATE TABLE IF NOT EXISTS grid_readings (
    id              BIGSERIAL PRIMARY KEY,
    reading_id      VARCHAR(60),
    timestamp       TIMESTAMPTZ NOT NULL,
    feeder_id       VARCHAR(20) NOT NULL,
    disco           VARCHAR(60),
    lga             VARCHAR(60),
    voltage_pu      NUMERIC(6,4),
    voltage_a       NUMERIC(8,2),
    voltage_b       NUMERIC(8,2),
    voltage_c       NUMERIC(8,2),
    current_a       NUMERIC(10,2),
    load_kva        NUMERIC(10,2),
    load_pct        NUMERIC(6,2),
    power_factor    NUMERIC(5,3),
    frequency_hz    NUMERIC(5,2),
    temperature_c   NUMERIC(5,1),
    oil_level_pct   NUMERIC(5,1),
    status          VARCHAR(20),
    alert_code      VARCHAR(20),
    alert_message   TEXT,
    is_energised    BOOLEAN,
    sla_deadline    TIMESTAMPTZ,
    escalation_path TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Indexes for Grafana queries
CREATE INDEX IF NOT EXISTS idx_readings_timestamp  ON grid_readings(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_readings_feeder      ON grid_readings(feeder_id);
CREATE INDEX IF NOT EXISTS idx_readings_status      ON grid_readings(status);
CREATE INDEX IF NOT EXISTS idx_readings_disco       ON grid_readings(disco);

-- Alert summary view
CREATE OR REPLACE VIEW vw_active_alerts AS
SELECT
    feeder_id, disco, lga, status, alert_code,
    alert_message, load_pct, voltage_pu,
    temperature_c, sla_deadline, escalation_path,
    timestamp AS alert_time
FROM grid_readings
WHERE status != 'NORMAL'
  AND timestamp > NOW() - INTERVAL '15 minutes'
ORDER BY
    CASE status
        WHEN 'CRITICAL' THEN 1
        WHEN 'FAULT'    THEN 2
        WHEN 'WARNING'  THEN 3
        ELSE 4
    END,
    timestamp DESC;

-- DisCo health summary view
CREATE OR REPLACE VIEW vw_disco_health AS
SELECT
    disco,
    COUNT(DISTINCT feeder_id)                         AS total_feeders,
    COUNT(DISTINCT feeder_id) FILTER
        (WHERE is_energised = true
         AND timestamp > NOW() - INTERVAL '1 minute') AS feeders_online,
    AVG(voltage_pu) FILTER
        (WHERE is_energised = true
         AND timestamp > NOW() - INTERVAL '5 minutes') AS avg_voltage_pu,
    AVG(load_pct)   FILTER
        (WHERE is_energised = true
         AND timestamp > NOW() - INTERVAL '5 minutes') AS avg_load_pct,
    COUNT(*) FILTER
        (WHERE status != 'NORMAL'
         AND timestamp > NOW() - INTERVAL '5 minutes') AS active_alerts
FROM grid_readings
GROUP BY disco;

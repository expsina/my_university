CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS marts;

CREATE TABLE IF NOT EXISTS raw.captures (
    capture_id VARCHAR PRIMARY KEY,
    source VARCHAR NOT NULL,
    scope VARCHAR NOT NULL,
    batch_manifest VARCHAR,
    batch_status VARCHAR,
    region_code VARCHAR,
    source_status VARCHAR NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ NOT NULL,
    expected_records BIGINT,
    loaded_records BIGINT,
    source_error VARCHAR,
    CHECK (started_at <= finished_at)
);

CREATE TABLE IF NOT EXISTS raw.responses (
    capture_id VARCHAR NOT NULL REFERENCES raw.captures (capture_id),
    file_path VARCHAR NOT NULL,
    kind VARCHAR NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    http_status INTEGER,
    PRIMARY KEY (capture_id, file_path)
);

CREATE TABLE IF NOT EXISTS staging.trudvsem_regions (
    region_code VARCHAR PRIMARY KEY,
    region_name VARCHAR NOT NULL,
    national_scope BOOLEAN NOT NULL
);

CREATE TABLE IF NOT EXISTS staging.vacancies (
    capture_id VARCHAR NOT NULL,
    vacancy_id VARCHAR NOT NULL,
    source_file VARCHAR NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    region_code VARCHAR NOT NULL,
    specialisation VARCHAR,
    job_name VARCHAR,
    employer_code VARCHAR,
    created_on DATE,
    modified_at TIMESTAMPTZ,
    salary_min DECIMAL(18, 2),
    salary_max DECIMAL(18, 2),
    currency VARCHAR,
    work_places INTEGER,
    PRIMARY KEY (capture_id, vacancy_id)
);

CREATE TABLE IF NOT EXISTS staging.vacancy_capture_quality (
    capture_id VARCHAR PRIMARY KEY,
    api_total_after BIGINT,
    api_total_min BIGINT,
    api_total_max BIGINT,
    rows_received BIGINT NOT NULL,
    duplicate_rows BIGINT NOT NULL,
    missing_offsets INTEGER[] NOT NULL,
    short_offsets INTEGER[] NOT NULL,
    failed_ranges VARCHAR[] NOT NULL,
    pending_ranges INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS staging.moex_daily (
    capture_id VARCHAR NOT NULL,
    instrument VARCHAR NOT NULL,
    board VARCHAR NOT NULL,
    trade_date DATE NOT NULL,
    source_file VARCHAR NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    close_value DOUBLE NOT NULL,
    open_value DOUBLE,
    high_value DOUBLE,
    low_value DOUBLE,
    currency VARCHAR,
    PRIMARY KEY (capture_id, instrument, board, trade_date)
);

CREATE TABLE IF NOT EXISTS staging.wordstat_dynamics (
    capture_id VARCHAR NOT NULL,
    period_start DATE NOT NULL,
    source_file VARCHAR NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    phrase VARCHAR NOT NULL,
    period VARCHAR NOT NULL,
    region_ids VARCHAR[] NOT NULL,
    devices VARCHAR[] NOT NULL,
    query_count BIGINT NOT NULL CHECK (query_count >= 0),
    query_share DOUBLE NOT NULL CHECK (query_share >= 0),
    PRIMARY KEY (capture_id, period_start)
);

CREATE TABLE IF NOT EXISTS staging.cbr_observations (
    capture_id VARCHAR NOT NULL,
    series VARCHAR NOT NULL CHECK (series IN ('key_rate', 'usd_rub', 'key_rate_decision')),
    effective_on DATE NOT NULL,
    announced_on DATE,
    value DECIMAL(18, 4) NOT NULL CHECK (value > 0),
    source_file VARCHAR NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    CHECK (announced_on <= effective_on),
    PRIMARY KEY (capture_id, series, effective_on)
);

-- Одна строка на региональную попытку, без склейки по дням или неделям.
CREATE OR REPLACE VIEW marts.vacancy_snapshots AS
SELECT
    c.capture_id,
    c.scope,
    c.batch_status,
    c.region_code,
    r.region_name,
    CAST(timezone('Europe/Moscow', c.finished_at) AS DATE) AS snapshot_date,
    c.started_at AS observed_from,
    c.finished_at AS observed_until,
    CASE WHEN c.loaded_records IS NOT NULL THEN c.finished_at END AS available_at,
    c.source_status,
    c.expected_records,
    c.loaded_records AS unique_listings,
    CASE
        WHEN c.loaded_records IS NULL THEN 'unavailable'
        WHEN q.capture_id IS NULL THEN 'consistent'
        WHEN c.source_status IN ('collected', 'consistent')
             AND c.expected_records = c.loaded_records
             AND q.api_total_after = c.loaded_records
             AND q.api_total_min = q.api_total_max
             AND q.duplicate_rows = 0 THEN 'consistent'
        ELSE 'partial'
    END AS quality_status,
    q.api_total_after,
    q.api_total_min,
    q.api_total_max,
    q.rows_received,
    q.duplicate_rows,
    q.missing_offsets,
    q.short_offsets,
    q.failed_ranges,
    q.pending_ranges
FROM raw.captures AS c
LEFT JOIN staging.trudvsem_regions AS r USING (region_code)
LEFT JOIN staging.vacancy_capture_quality AS q USING (capture_id)
WHERE c.source = 'trudvsem';

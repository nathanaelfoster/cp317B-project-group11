-- REP-2: Transit Data Storage
-- Static schedule tables mirror GTFS. trip_updates holds every recorded arrival,
-- linked to its trip and stop, with the service date and time it was recorded.

CREATE TABLE IF NOT EXISTS stops (
    stop_id             TEXT PRIMARY KEY,
    stop_code           TEXT,
    stop_name           TEXT NOT NULL,
    lat                 REAL NOT NULL,
    lon                 REAL NOT NULL,
    wheelchair_boarding INTEGER NOT NULL DEFAULT 0  -- 0 unknown, 1 accessible, 2 not accessible
);

CREATE TABLE IF NOT EXISTS routes (
    route_id    TEXT PRIMARY KEY,
    short_name  TEXT,
    long_name   TEXT,
    route_type  INTEGER
);

CREATE TABLE IF NOT EXISTS trips (
    trip_id               TEXT PRIMARY KEY,
    route_id              TEXT NOT NULL REFERENCES routes(route_id),
    service_id            TEXT NOT NULL,
    headsign              TEXT,
    wheelchair_accessible INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_trips_route ON trips(route_id);

CREATE TABLE IF NOT EXISTS stop_times (
    trip_id        TEXT NOT NULL REFERENCES trips(trip_id),
    stop_sequence  INTEGER NOT NULL,
    stop_id        TEXT NOT NULL REFERENCES stops(stop_id),
    arrival_secs   INTEGER NOT NULL,  -- seconds after midnight; may exceed 86400
    departure_secs INTEGER NOT NULL,
    PRIMARY KEY (trip_id, stop_sequence)
);
CREATE INDEX IF NOT EXISTS idx_stop_times_stop ON stop_times(stop_id, arrival_secs);
CREATE INDEX IF NOT EXISTS idx_stop_times_trip_stop ON stop_times(trip_id, stop_id);

CREATE TABLE IF NOT EXISTS calendar (
    service_id TEXT PRIMARY KEY,
    monday INTEGER, tuesday INTEGER, wednesday INTEGER, thursday INTEGER,
    friday INTEGER, saturday INTEGER, sunday INTEGER,
    start_date TEXT,  -- YYYYMMDD
    end_date   TEXT
);

CREATE TABLE IF NOT EXISTS calendar_dates (
    service_id     TEXT NOT NULL,
    date           TEXT NOT NULL,  -- YYYYMMDD
    exception_type INTEGER NOT NULL,  -- 1 added, 2 removed
    PRIMARY KEY (service_id, date)
);

-- One row per trip, stop and service day. Each collection overwrites the row
-- with the newest prediction, so after the bus passes the row holds its
-- recorded arrival.
CREATE TABLE IF NOT EXISTS trip_updates (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id            TEXT NOT NULL REFERENCES trips(trip_id),
    stop_id            TEXT NOT NULL REFERENCES stops(stop_id),
    route_id           TEXT NOT NULL,
    service_date       TEXT NOT NULL,     -- YYYY-MM-DD
    service_dow        INTEGER NOT NULL,  -- 0 Monday .. 6 Sunday
    scheduled_secs     INTEGER NOT NULL,  -- scheduled arrival, seconds after midnight
    scheduled_arrival  TEXT NOT NULL,     -- ISO 8601 with offset
    predicted_arrival  TEXT,              -- ISO 8601 with offset; NULL when cancelled
    delay_seconds      INTEGER,
    cancelled          INTEGER NOT NULL DEFAULT 0,
    recorded_at        TEXT NOT NULL,
    UNIQUE (trip_id, stop_id, service_date)
);
CREATE INDEX IF NOT EXISTS idx_tu_stop ON trip_updates(stop_id, service_dow, scheduled_secs);
CREATE INDEX IF NOT EXISTS idx_tu_route ON trip_updates(route_id, service_dow, scheduled_secs);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id     TEXT PRIMARY KEY,
    header       TEXT,
    description  TEXT,
    effect       TEXT,
    cause        TEXT,
    active_start TEXT,
    active_end   TEXT,
    active       INTEGER NOT NULL DEFAULT 1,
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alert_entities (
    alert_id TEXT NOT NULL REFERENCES alerts(alert_id),
    route_id TEXT,
    stop_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_alert_entities_alert ON alert_entities(alert_id);

-- Data Reliability NFR: every collection attempt is logged, success or not.
CREATE TABLE IF NOT EXISTS collection_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    attempted_at TEXT NOT NULL,
    success      INTEGER NOT NULL,
    trip_updates INTEGER NOT NULL DEFAULT 0,
    alerts       INTEGER NOT NULL DEFAULT 0,
    duration_ms  INTEGER,
    message      TEXT
);

-- UI-6a: logins and barrier reports (see the Sprint 3 API contract).
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,          -- werkzeug.security, never plain text
    role          TEXT NOT NULL DEFAULT 'rider'
                  CHECK (role IN ('rider', 'analyst', 'admin')),
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS barrier_reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    stop_id     TEXT NOT NULL REFERENCES stops(stop_id),
    user_id     INTEGER NOT NULL REFERENCES users(id),
    category    TEXT NOT NULL
                CHECK (category IN ('ramp', 'elevator', 'snow_ice', 'sidewalk', 'shelter', 'other')),
    description TEXT NOT NULL,            -- 1 to 500 characters
    status      TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'under_review', 'resolved')),
    created_at  TEXT NOT NULL,            -- ISO 8601 with offset, like trip_updates
    updated_at  TEXT NOT NULL,
    resolved_at TEXT                      -- set when status becomes 'resolved'
);
CREATE INDEX IF NOT EXISTS idx_reports_stop ON barrier_reports(stop_id, status);
CREATE INDEX IF NOT EXISTS idx_reports_user ON barrier_reports(user_id, created_at);

CREATE TABLE IF NOT EXISTS report_status_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id  INTEGER NOT NULL REFERENCES barrier_reports(id),
    old_status TEXT,                      -- NULL for the first 'open' row
    new_status TEXT NOT NULL,
    changed_by INTEGER REFERENCES users(id),
    changed_at TEXT NOT NULL
);

-- UI-7: trips a rider saves, can share with other riders, and that others can follow.
-- A trip is one connection: the stop where the rider switches and the two buses.
CREATE TABLE IF NOT EXISTS saved_trips (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    name            TEXT NOT NULL,            -- 1 to 60 characters
    stop_id         TEXT NOT NULL REFERENCES stops(stop_id),
    from_route      TEXT NOT NULL REFERENCES routes(route_id),
    from_headsign   TEXT,
    to_route        TEXT NOT NULL REFERENCES routes(route_id),
    to_headsign     TEXT,
    accessible_only INTEGER NOT NULL DEFAULT 0,
    note            TEXT,                     -- up to 200 characters
    shared          INTEGER NOT NULL DEFAULT 0,  -- 1 lists it for every rider
    created_at      TEXT NOT NULL,            -- ISO 8601 with offset
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trips_user ON saved_trips(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_trips_shared ON saved_trips(shared, stop_id);

CREATE TABLE IF NOT EXISTS trip_follows (
    trip_id    INTEGER NOT NULL REFERENCES saved_trips(id),
    user_id    INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (trip_id, user_id)
);

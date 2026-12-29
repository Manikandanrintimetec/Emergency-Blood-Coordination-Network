-- Emergency Blood Coordination Network
-- PostgreSQL 16 schema + demo seed
-- Database: emergency_blood_coordination_network
-- Hospitals, units and network config only. No users or passwords.

BEGIN;

-- ---------------------------------------------------------------------------
-- DROP (safe re-run)
-- ---------------------------------------------------------------------------
DROP TABLE IF EXISTS otp_challenges CASCADE;
DROP TABLE IF EXISTS emergency_releases CASCADE;
DROP TABLE IF EXISTS request_documents CASCADE;
DROP TABLE IF EXISTS pledges CASCADE;
DROP TABLE IF EXISTS share_links CASCADE;
DROP TABLE IF EXISTS audit_logs CASCADE;
DROP TABLE IF EXISTS notifications CASCADE;
DROP TABLE IF EXISTS tracking_links CASCADE;
DROP TABLE IF EXISTS unit_test_results CASCADE;
DROP TABLE IF EXISTS donations CASCADE;
DROP TABLE IF EXISTS donor_screenings CASCADE;
DROP TABLE IF EXISTS donation_appointments CASCADE;
DROP TABLE IF EXISTS donor_alerts CASCADE;
DROP TABLE IF EXISTS donors CASCADE;
DROP TABLE IF EXISTS transfers CASCADE;
DROP TABLE IF EXISTS reservations CASCADE;
DROP TABLE IF EXISTS offers CASCADE;
DROP TABLE IF EXISTS requests CASCADE;
DROP TABLE IF EXISTS blood_units CASCADE;
DROP TABLE IF EXISTS user_roles CASCADE;
DROP TABLE IF EXISTS users CASCADE;
DROP TABLE IF EXISTS network_config CASCADE;
DROP TABLE IF EXISTS hospitals CASCADE;

-- ---------------------------------------------------------------------------
-- CREATE
-- ---------------------------------------------------------------------------
CREATE TABLE hospitals (
    id                  SERIAL PRIMARY KEY,
    name                VARCHAR(255) NOT NULL UNIQUE,
    licence_number      VARCHAR(128) NOT NULL,
    address             VARCHAR(512) NOT NULL,
    latitude            DOUBLE PRECISION NOT NULL,
    longitude           DOUBLE PRECISION NOT NULL,
    status              VARCHAR(32) NOT NULL DEFAULT 'active',
    is_blood_centre     BOOLEAN NOT NULL DEFAULT TRUE,
    stock_confirmed_at  TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE network_config (
    id                          SERIAL PRIMARY KEY,
    top_n_critical              INTEGER NOT NULL DEFAULT 5,
    top_n_default               INTEGER NOT NULL DEFAULT 3,
    radius_ladder_km            VARCHAR(128) NOT NULL DEFAULT '10,25,50,100',
    max_radius_km               INTEGER NOT NULL DEFAULT 100,
    timeout_critical_minutes    INTEGER NOT NULL DEFAULT 5,
    timeout_urgent_minutes      INTEGER NOT NULL DEFAULT 15,
    timeout_normal_minutes      INTEGER NOT NULL DEFAULT 45,
    hold_critical_minutes       INTEGER NOT NULL DEFAULT 20,
    hold_urgent_minutes         INTEGER NOT NULL DEFAULT 45,
    hold_normal_minutes         INTEGER NOT NULL DEFAULT 240,
    stale_stock_warning_hours   INTEGER NOT NULL DEFAULT 12,
    stale_stock_exclude_hours   INTEGER NOT NULL DEFAULT 72,
    donor_lead_time_hours       INTEGER NOT NULL DEFAULT 72,
    tracking_link_ttl_hours     INTEGER NOT NULL DEFAULT 72,
    hold_cutoff_before_needed_by_minutes INTEGER NOT NULL DEFAULT 0,
    donor_invite_timeout_hours  INTEGER NOT NULL DEFAULT 24,
    donor_max_radius_km         INTEGER NOT NULL DEFAULT 50,
    temporary_deferral_days     INTEGER NOT NULL DEFAULT 90,
    donor_invites_per_unit      INTEGER NOT NULL DEFAULT 3,
    donor_max_invites_per_week  INTEGER NOT NULL DEFAULT 2,
    donor_min_age               INTEGER NOT NULL DEFAULT 18,
    donor_max_age               INTEGER NOT NULL DEFAULT 65,
    donor_min_weight_kg         INTEGER NOT NULL DEFAULT 50,
    donor_min_gap_days          INTEGER NOT NULL DEFAULT 90
);

CREATE TABLE users (
    id                SERIAL PRIMARY KEY,
    email             VARCHAR(255) NOT NULL UNIQUE,
    full_name         VARCHAR(255) NOT NULL,
    hashed_password   VARCHAR(255) NOT NULL,
    hospital_id       INTEGER REFERENCES hospitals(id),
    is_active         BOOLEAN NOT NULL DEFAULT TRUE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_users_email ON users (email);

CREATE TABLE user_roles (
    id       SERIAL PRIMARY KEY,
    user_id  INTEGER NOT NULL REFERENCES users(id),
    role     VARCHAR(64) NOT NULL,
    CONSTRAINT uq_user_role UNIQUE (user_id, role)
);

CREATE TABLE blood_units (
    id           SERIAL PRIMARY KEY,
    unit_code    VARCHAR(64) NOT NULL UNIQUE,
    hospital_id  INTEGER NOT NULL REFERENCES hospitals(id),
    blood_group  VARCHAR(8) NOT NULL,
    component    VARCHAR(32) NOT NULL,
    expires_at   DATE NOT NULL,
    status       VARCHAR(32) NOT NULL DEFAULT 'Available',
    donation_id  INTEGER,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_blood_units_unit_code ON blood_units (unit_code);
CREATE INDEX ix_blood_units_group ON blood_units (blood_group);
CREATE INDEX ix_blood_units_component ON blood_units (component);
CREATE INDEX ix_blood_units_status ON blood_units (status);
CREATE INDEX ix_blood_units_match ON blood_units (hospital_id, blood_group, component, status);

CREATE TABLE requests (
    id                    SERIAL PRIMARY KEY,
    public_code           VARCHAR(32) NOT NULL UNIQUE,
    hospital_id           INTEGER NOT NULL REFERENCES hospitals(id),
    created_by_id         INTEGER REFERENCES users(id),
    blood_group           VARCHAR(8) NOT NULL,
    component             VARCHAR(32) NOT NULL,
    units_required        INTEGER NOT NULL,
    priority              VARCHAR(16) NOT NULL,
    needed_by             TIMESTAMPTZ NOT NULL,
    status                VARCHAR(64) NOT NULL DEFAULT 'Searching',
    current_radius_km     INTEGER NOT NULL DEFAULT 10,
    current_wave          INTEGER NOT NULL DEFAULT 0,
    remaining_shortage    INTEGER NOT NULL DEFAULT 0,
    notes                 TEXT,
    patient_ref           VARCHAR(128),
    contact_email         VARCHAR(255),
    contact_phone         VARCHAR(32),
    is_public_submission  BOOLEAN NOT NULL DEFAULT FALSE,
    status_changed_at     TIMESTAMPTZ,
    fully_allocated_at    TIMESTAMPTZ,
    family_calls          INTEGER NOT NULL DEFAULT 0,
    allow_compatible_substitution BOOLEAN NOT NULL DEFAULT FALSE,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_requests_public_code ON requests (public_code);
CREATE INDEX ix_requests_status ON requests (status);

CREATE TABLE offers (
    id               SERIAL PRIMARY KEY,
    request_id       INTEGER NOT NULL REFERENCES requests(id),
    hospital_id      INTEGER NOT NULL REFERENCES hospitals(id),
    wave             INTEGER NOT NULL,
    radius_km        INTEGER NOT NULL,
    units_requested  INTEGER NOT NULL,
    units_accepted   INTEGER NOT NULL DEFAULT 0,
    status           VARCHAR(32) NOT NULL DEFAULT 'Open',
    reject_reason    VARCHAR(512),
    expires_at       TIMESTAMPTZ NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_offers_request_status ON offers (request_id, status);

CREATE TABLE reservations (
    id               SERIAL PRIMARY KEY,
    request_id       INTEGER NOT NULL REFERENCES requests(id),
    unit_id          INTEGER NOT NULL REFERENCES blood_units(id),
    hospital_id      INTEGER NOT NULL REFERENCES hospitals(id),
    status           VARCHAR(32) NOT NULL DEFAULT 'Active',
    hold_expires_at  TIMESTAMPTZ NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- One live reservation per unit; released and expired ones are history.
CREATE UNIQUE INDEX uq_reservations_live_unit ON reservations (unit_id)
    WHERE status IN ('Active', 'Committed');
CREATE INDEX ix_reservations_request ON reservations (request_id);
CREATE INDEX ix_reservations_hold ON reservations (hold_expires_at);

CREATE TABLE transfers (
    id                SERIAL PRIMARY KEY,
    reservation_id    INTEGER NOT NULL UNIQUE REFERENCES reservations(id),
    from_hospital_id  INTEGER NOT NULL REFERENCES hospitals(id),
    to_hospital_id    INTEGER NOT NULL REFERENCES hospitals(id),
    status            VARCHAR(32) NOT NULL DEFAULT 'Pending dispatch',
    dispatched_at     TIMESTAMPTZ,
    received_at       TIMESTAMPTZ
);

CREATE TABLE donors (
    id                  SERIAL PRIMARY KEY,
    user_id             INTEGER NOT NULL UNIQUE REFERENCES users(id),
    blood_group         VARCHAR(8) NOT NULL,
    home_pincode        VARCHAR(16) NOT NULL,
    age                 INTEGER,
    weight_kg           DOUBLE PRECISION,
    last_donation_date  DATE,
    available           BOOLEAN NOT NULL DEFAULT TRUE,
    consent             BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE donor_alerts (
    id          SERIAL PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    donor_id    INTEGER NOT NULL REFERENCES donors(id),
    status      VARCHAR(32) NOT NULL DEFAULT 'Invited',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE donation_appointments (
    id               SERIAL PRIMARY KEY,
    donor_alert_id   INTEGER NOT NULL REFERENCES donor_alerts(id),
    blood_centre_id  INTEGER NOT NULL REFERENCES hospitals(id),
    slot_at          TIMESTAMPTZ NOT NULL,
    status           VARCHAR(32) NOT NULL DEFAULT 'Booked',
    weight_kg        DOUBLE PRECISION,
    systolic_bp      INTEGER,
    diastolic_bp     INTEGER,
    pulse_bpm        INTEGER,
    temperature_c    DOUBLE PRECISION
);

CREATE TABLE donor_screenings (
    id                      SERIAL PRIMARY KEY,
    appointment_id          INTEGER NOT NULL UNIQUE REFERENCES donation_appointments(id),
    questionnaire_complete  BOOLEAN NOT NULL DEFAULT FALSE,
    identity_verified       BOOLEAN NOT NULL DEFAULT TRUE,
    haemoglobin_g_dl        DOUBLE PRECISION,
    decision                VARCHAR(32) NOT NULL,
    decided_by_id           INTEGER NOT NULL REFERENCES users(id),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE donations (
    id              SERIAL PRIMARY KEY,
    appointment_id  INTEGER NOT NULL REFERENCES donation_appointments(id),
    donor_id        INTEGER NOT NULL REFERENCES donors(id),
    hospital_id     INTEGER NOT NULL REFERENCES hospitals(id),
    collected_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE unit_test_results (
    id                    SERIAL PRIMARY KEY,
    unit_id               INTEGER NOT NULL REFERENCES blood_units(id),
    grouping_ok           BOOLEAN NOT NULL,
    infection_screen_ok   BOOLEAN NOT NULL,
    notes                 TEXT,
    recorded_by_id        INTEGER NOT NULL REFERENCES users(id),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE tracking_links (
    id          SERIAL PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    token_hash  VARCHAR(128) NOT NULL UNIQUE,
    expires_at  TIMESTAMPTZ NOT NULL,
    revoked_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE notifications (
    id           SERIAL PRIMARY KEY,
    user_id      INTEGER REFERENCES users(id),
    hospital_id  INTEGER REFERENCES hospitals(id),
    title        VARCHAR(255) NOT NULL,
    body         TEXT NOT NULL,
    is_read      BOOLEAN NOT NULL DEFAULT FALSE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE audit_logs (
    id           SERIAL PRIMARY KEY,
    actor_id     INTEGER REFERENCES users(id),
    hospital_id  INTEGER REFERENCES hospitals(id),
    action       VARCHAR(128) NOT NULL,
    entity_type  VARCHAR(64) NOT NULL,
    entity_id    VARCHAR(64) NOT NULL,
    meta_json    TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_audit_logs_hospital_id ON audit_logs (hospital_id);

CREATE TABLE share_links (
    id          SERIAL PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    token_hash  VARCHAR(128) NOT NULL UNIQUE,
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    expires_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE request_documents (
    id             SERIAL PRIMARY KEY,
    request_id     INTEGER NOT NULL REFERENCES requests(id),
    original_name  VARCHAR(255) NOT NULL,
    stored_name    VARCHAR(255) NOT NULL UNIQUE,
    content_type   VARCHAR(128) NOT NULL,
    size_bytes     INTEGER NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_request_documents_request_id ON request_documents (request_id);

CREATE TABLE emergency_releases (
    id              SERIAL PRIMARY KEY,
    request_id      INTEGER NOT NULL UNIQUE REFERENCES requests(id),
    recorded_by_id  INTEGER NOT NULL REFERENCES users(id),
    reason          VARCHAR(500) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE otp_challenges (
    id           SERIAL PRIMARY KEY,
    email        VARCHAR(255) NOT NULL,
    purpose      VARCHAR(32) NOT NULL,
    public_code  VARCHAR(32),
    code_hash    VARCHAR(128) NOT NULL,
    expires_at   TIMESTAMPTZ NOT NULL,
    attempts     INTEGER NOT NULL DEFAULT 0,
    consumed_at  TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_otp_challenges_email ON otp_challenges (email);

CREATE TABLE pledges (
    id              SERIAL PRIMARY KEY,
    share_link_id   INTEGER NOT NULL REFERENCES share_links(id),
    name            VARCHAR(128) NOT NULL,
    contact_masked  VARCHAR(64) NOT NULL,
    contact_encrypted TEXT,
    blood_group     VARCHAR(8),
    status          VARCHAR(32) NOT NULL DEFAULT 'pledged',
    notes           TEXT,
    appointment_id  INTEGER REFERENCES donation_appointments(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- INSERT — hospitals (Chennai area)
-- ---------------------------------------------------------------------------
INSERT INTO hospitals (id, name, licence_number, address, latitude, longitude, status, is_blood_centre, stock_confirmed_at)
VALUES
    (1, 'City Care Hospital',          'LIC-CC-001', 'Anna Nagar, Chennai',       13.0850, 80.2101, 'active', TRUE, NOW()),
    (2, 'Harbor Blood Centre',         'LIC-HB-002', 'Royapuram, Chennai',        13.1130, 80.2940, 'active', TRUE, NOW()),
    (3, 'Metro General',               'LIC-MG-003', 'T Nagar, Chennai',          13.0418, 80.2341, 'active', TRUE, NOW()),
    (4, 'Eastside Medical',            'LIC-EM-004', 'Sholinganallur, Chennai',   12.9010, 80.2279, 'active', TRUE, NOW()),
    (5, 'Northline Hospital',          'LIC-NL-005', 'Madhavaram, Chennai',       13.1480, 80.2310, 'active', TRUE, NOW()),
    (6, 'Lakeview Clinic Blood Bank',  'LIC-LV-006', 'Porur, Chennai',            13.0380, 80.1560, 'active', TRUE, NOW());

-- ---------------------------------------------------------------------------
-- INSERT — network rules
-- ---------------------------------------------------------------------------
INSERT INTO network_config (
    id, top_n_critical, top_n_default, radius_ladder_km, max_radius_km,
    timeout_critical_minutes, timeout_urgent_minutes, timeout_normal_minutes,
    hold_critical_minutes, hold_urgent_minutes, hold_normal_minutes,
    stale_stock_warning_hours, stale_stock_exclude_hours,
    donor_lead_time_hours, tracking_link_ttl_hours,
    hold_cutoff_before_needed_by_minutes, donor_invite_timeout_hours, donor_max_radius_km,
    temporary_deferral_days
) VALUES (
    1, 5, 3, '10,25,50,100', 100,
    5, 15, 45,
    20, 45, 240,
    12, 72,
    72, 72,
    0, 24, 50,
    90
);

-- ---------------------------------------------------------------------------
-- Users, roles and donors are NOT inserted here.
-- Run  python -m app.seed  from the backend folder. It creates each demo user
-- with its own random password and prints it once.
-- ---------------------------------------------------------------------------

-- ---------------------------------------------------------------------------
-- INSERT — available units
-- ---------------------------------------------------------------------------
INSERT INTO blood_units (id, unit_code, hospital_id, blood_group, component, expires_at, status)
VALUES
    (1,  'CC-2026-0142', 1, 'AB+', 'RED_CELLS', CURRENT_DATE + 25, 'Available'),
    (2,  'CC-2026-0143', 1, 'O+',  'RED_CELLS', CURRENT_DATE + 18, 'Available'),
    (3,  'HB-2026-0088', 2, 'AB+', 'RED_CELLS', CURRENT_DATE + 30, 'Available'),
    (4,  'HB-2026-0089', 2, 'AB+', 'RED_CELLS', CURRENT_DATE + 22, 'Available'),
    (5,  'HB-2026-0090', 2, 'AB+', 'RED_CELLS', CURRENT_DATE + 12, 'Available'),
    (6,  'MG-2026-0201', 3, 'AB+', 'RED_CELLS', CURRENT_DATE + 20, 'Available'),
    (7,  'MG-2026-0202', 3, 'AB+', 'RED_CELLS', CURRENT_DATE + 15, 'Available'),
    (8,  'MG-2026-0203', 3, 'A+',  'RED_CELLS', CURRENT_DATE + 10, 'Available'),
    (9,  'EM-2026-0301', 4, 'AB+', 'RED_CELLS', CURRENT_DATE + 28, 'Available'),
    (10, 'NL-2026-0401', 5, 'O-',  'RED_CELLS', CURRENT_DATE + 14, 'Available');

-- Requests, offers, reservations, transfers, alerts, donations, tracking,
-- notifications, audit, pledges stay empty. The application writes those rows.

-- ---------------------------------------------------------------------------
-- Reset sequences so the next app insert does not collide
-- ---------------------------------------------------------------------------
SELECT setval('hospitals_id_seq',     (SELECT MAX(id) FROM hospitals));
SELECT setval('network_config_id_seq',(SELECT MAX(id) FROM network_config));
SELECT setval('blood_units_id_seq',   (SELECT MAX(id) FROM blood_units));

COMMIT;

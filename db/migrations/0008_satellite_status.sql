-- SATCAT status for the starter satellite set (issue #118, ADR 0039).
-- The runner wraps this file in one transaction. Do not add BEGIN or COMMIT.
-- 0001 already created the read-only role.
--
-- One row is one catalog number. This is not a hypertable: the key is
-- the object, not a time series. Decay is confirmed only when
-- decay_date is set and ops_status_code is D (CelesTrak: Decayed/Deorbited).
-- GET /api/v1/satellite-decay is the perigee rate in km/day. This table
-- is served at GET /api/v1/satellite-status.
--
-- Checked 2026-12-21 against
-- https://celestrak.org/satcat/records.php?CATNR=28485&FORMAT=json
-- and https://celestrak.org/satcat/status.php

CREATE TABLE satellite_status (
    norad_cat_id integer PRIMARY KEY,
    object_name text NOT NULL,
    object_id text NOT NULL,
    ops_status_code text,
    launch_date date,
    decay_date date,
    orbit_type text,
    lifetime_days integer,
    decay_scenario text,
    decay_scenario_note text,
    drag_status text NOT NULL,
    drag_note text,
    source text NOT NULL,
    confirmed_at timestamptz,
    updated_at timestamptz NOT NULL,
    CONSTRAINT satellite_status_catnr_positive CHECK (norad_cat_id > 0),
    CONSTRAINT satellite_status_name_not_blank CHECK (object_name <> ''),
    CONSTRAINT satellite_status_object_id_not_blank CHECK (object_id <> ''),
    CONSTRAINT satellite_status_lifetime_nonnegative CHECK (
        lifetime_days IS NULL OR lifetime_days >= 0
    ),
    CONSTRAINT satellite_status_drag_status CHECK (
        drag_status IN ('not_applicable', 'unavailable', 'estimated')
    ),
    CONSTRAINT satellite_status_source CHECK (source = 'celestrak-satcat'),
    CONSTRAINT satellite_status_confirmed_needs_decay CHECK (
        confirmed_at IS NULL
        OR (decay_date IS NOT NULL AND ops_status_code = 'D')
    )
);

COMMENT ON TABLE satellite_status IS
    'CelesTrak SATCAT status for the starter set. confirmed_at is set only when DECAY_DATE and OPS_STATUS_CODE D are both present.';
COMMENT ON COLUMN satellite_status.ops_status_code IS
    'SATCAT OPS_STATUS_CODE. D means Decayed/Deorbited.';
COMMENT ON COLUMN satellite_status.decay_date IS
    'SATCAT DECAY_DATE. Empty in the JSON becomes NULL.';
COMMENT ON COLUMN satellite_status.lifetime_days IS
    'decay_date minus launch_date, in days. NULL until both dates exist.';
COMMENT ON COLUMN satellite_status.decay_scenario IS
    'uncontrolled_reentry, unclassified, or NULL while the object is not confirmed decayed.';
COMMENT ON COLUMN satellite_status.drag_status IS
    'not_applicable while on orbit. unavailable when decayed and the inputs cannot support an estimate. estimated is reserved.';
COMMENT ON COLUMN satellite_status.source IS
    'celestrak-satcat. Space-Track is not written here.';
COMMENT ON COLUMN satellite_status.confirmed_at IS
    'When this poller first confirmed decay. Later SATCAT days keep the first timestamp.';

\getenv ti_readonly_user TI_READONLY_USER
GRANT SELECT ON TABLE satellite_status TO :"ti_readonly_user";

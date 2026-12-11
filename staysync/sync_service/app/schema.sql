-- btree_gist lets PostgreSQL combine equality (business and room) with the
-- date-range overlap operator in one atomic exclusion constraint.
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE IF NOT EXISTS integration_keys (
    key_hash TEXT PRIMARY KEY,
    business_id TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS integration_keys_business_source_idx
    ON integration_keys (business_id, source) WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS workpeg_signing_keys (
    business_id TEXT NOT NULL,
    key_id TEXT NOT NULL,
    derived_key TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    retire_at TIMESTAMPTZ,
    PRIMARY KEY (business_id, key_id)
);

ALTER TABLE workpeg_signing_keys
    ADD COLUMN IF NOT EXISTS retire_at TIMESTAMPTZ;

ALTER TABLE workpeg_signing_keys
    ALTER COLUMN derived_key TYPE TEXT;

CREATE TABLE IF NOT EXISTS workpeg_permission_keys (
    grant_id TEXT NOT NULL,
    business_id TEXT NOT NULL,
    key_id TEXT NOT NULL,
    sequence BIGINT NOT NULL,
    encrypted_key TEXT NOT NULL,
    table_id TEXT,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at TIMESTAMPTZ,
    PRIMARY KEY (grant_id, key_id)
);

CREATE INDEX IF NOT EXISTS workpeg_permission_keys_business_idx
    ON workpeg_permission_keys (business_id) WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS workpeg_permission_deliveries (
    delivery_id TEXT PRIMARY KEY,
    completed_at TIMESTAMPTZ,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE workpeg_permission_deliveries
    ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS rooms (
    business_id TEXT NOT NULL,
    room_id TEXT NOT NULL,
    code TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (business_id, room_id)
);

CREATE TABLE IF NOT EXISTS workpeg_business_state (
    business_id TEXT PRIMARY KEY,
    legacy_reservations_imported_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS rooms_business_code_unique_idx
    ON rooms (business_id, lower(code)) WHERE code <> '';

CREATE TABLE IF NOT EXISTS room_mappings (
    business_id TEXT NOT NULL,
    source TEXT NOT NULL,
    external_room_id TEXT NOT NULL,
    room_id TEXT NOT NULL,
    PRIMARY KEY (business_id, source, external_room_id),
    FOREIGN KEY (business_id, room_id)
        REFERENCES rooms (business_id, room_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reservations (
    id BIGSERIAL PRIMARY KEY,
    business_id TEXT NOT NULL,
    reservation_key TEXT NOT NULL,
    room_id TEXT NOT NULL,
    check_in DATE NOT NULL,
    check_out DATE NOT NULL,
    guest_name TEXT NOT NULL DEFAULT '',
    guest_phone TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    external_booking_id TEXT,
    status TEXT NOT NULL DEFAULT 'confirmed'
        CHECK (status IN ('pending', 'confirmed', 'checked_in', 'cancelled')),
    revision BIGINT NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (business_id, reservation_key),
    UNIQUE (business_id, source, external_booking_id),
    CHECK (check_out > check_in),
    EXCLUDE USING gist (
        business_id WITH =,
        room_id WITH =,
        daterange(check_in, check_out, '[)') WITH &&
    ) WHERE (status IN ('pending', 'confirmed', 'checked_in'))
);

-- A provider may send cancellation before a delayed create/update webhook.
-- Keep a tombstone by external id so an out-of-order event cannot resurrect it.
CREATE TABLE IF NOT EXISTS channel_cancellations (
    business_id TEXT NOT NULL,
    source TEXT NOT NULL,
    external_booking_id TEXT NOT NULL,
    cancelled_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (business_id, source, external_booking_id)
);

CREATE INDEX IF NOT EXISTS reservations_business_dates_idx
    ON reservations (business_id, check_in, check_out);

CREATE TABLE IF NOT EXISTS workpeg_outbox (
    id BIGSERIAL PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    business_id TEXT NOT NULL,
    row_data JSONB NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at TIMESTAMPTZ,
    last_error_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS workpeg_outbox_pending_idx
    ON workpeg_outbox (next_attempt_at, id) WHERE delivered_at IS NULL;

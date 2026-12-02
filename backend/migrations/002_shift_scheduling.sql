ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('analyst','reviewer','reader','leader'));

CREATE TABLE shifts (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id),
    created_by uuid NOT NULL REFERENCES users(id),
    capacity integer NOT NULL CHECK (capacity BETWEEN 1 AND 50),
    selected_profiles jsonb NOT NULL CHECK (jsonb_typeof(selected_profiles) = 'array'),
    zone_size integer NOT NULL CHECK (zone_size BETWEEN 1 AND 24),
    zone_step integer NOT NULL CHECK (zone_step BETWEEN 1 AND 24),
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open','halted')),
    seq integer NOT NULL DEFAULT 0,
    request_key text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (created_by, request_key)
);
CREATE TABLE shift_records (
    id uuid PRIMARY KEY,
    shift_id uuid NOT NULL REFERENCES shifts(id),
    seq integer NOT NULL,
    board text NOT NULL,
    total_residue_area double precision NOT NULL CHECK (total_residue_area >= 0),
    readings jsonb NOT NULL CHECK (jsonb_typeof(readings) = 'array'),
    created_by uuid NOT NULL REFERENCES users(id),
    request_key text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (shift_id, created_by, request_key)
);
CREATE INDEX shift_records_asof ON shift_records (shift_id, board, seq DESC);
CREATE TABLE shift_claims (
    id uuid PRIMARY KEY,
    shift_id uuid NOT NULL REFERENCES shifts(id),
    seq integer NOT NULL,
    zone_id text NOT NULL,
    board text NOT NULL,
    positions jsonb NOT NULL CHECK (jsonb_typeof(positions) = 'array'),
    workstation integer NOT NULL CHECK (workstation >= 1),
    claimed_by uuid NOT NULL REFERENCES users(id),
    request_key text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (shift_id, zone_id),
    UNIQUE (shift_id, claimed_by, request_key)
);
CREATE INDEX shift_claims_asof ON shift_claims (shift_id, seq);
CREATE TABLE shift_events (
    shift_id uuid NOT NULL REFERENCES shifts(id),
    seq integer NOT NULL,
    kind text NOT NULL CHECK (kind IN ('open','record','claim')),
    actor_id uuid NOT NULL REFERENCES users(id),
    payload jsonb NOT NULL,
    plan jsonb NOT NULL,
    state text NOT NULL CHECK (state IN ('open','halted')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (shift_id, seq)
);

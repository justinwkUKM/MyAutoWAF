-- One control row for the single demo shop. Only the local CLI can change stopped.
CREATE TABLE control (
    id boolean PRIMARY KEY CHECK (id),
    stopped boolean NOT NULL DEFAULT false,
    since timestamptz NOT NULL DEFAULT clock_timestamp(),
    blocked_until timestamptz
);
INSERT INTO control (id) VALUES (true);

-- Only the two fixture routes enter this rolling window. No client identifiers.
CREATE TABLE observations (
    observed_at timestamptz NOT NULL,
    mode text NOT NULL CHECK (mode IN ('alert', 'enforce')),
    status smallint NOT NULL
);
CREATE INDEX ON observations (observed_at);

-- Canary telemetry & offline AI decoy tables (separate from observations; zero PII).
CREATE TABLE canary_hits (
    id bigserial PRIMARY KEY,
    observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    mode text NOT NULL CHECK (mode IN ('shadow', 'alert', 'enforce', 'tarpit')),
    surface text NOT NULL,
    signal text NOT NULL,
    session_hash text,
    tarpit_depth smallint NOT NULL DEFAULT 0 CHECK (tarpit_depth >= 0)
);
CREATE INDEX canary_hits_observed_idx ON canary_hits (observed_at);
CREATE INDEX canary_hits_session_idx ON canary_hits (session_hash, id DESC);

CREATE TABLE canary_sessions (
    session_hash text PRIMARY KEY,
    first_seen timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_seen timestamptz NOT NULL DEFAULT clock_timestamp(),
    hit_count integer NOT NULL DEFAULT 1 CHECK (hit_count >= 0),
    tarpit_depth smallint NOT NULL DEFAULT 0 CHECK (tarpit_depth >= 0),
    ua_swapped boolean NOT NULL DEFAULT false,
    repaired_canary boolean NOT NULL DEFAULT false,
    cadence_bucket text NOT NULL DEFAULT 'unknown',
    last_ua_hash text
);
CREATE INDEX canary_sessions_last_seen_idx ON canary_sessions (last_seen);

CREATE TABLE canary_templates (
    id text PRIMARY KEY,
    surface text NOT NULL,
    route_pattern text NOT NULL,
    status smallint NOT NULL CHECK (status BETWEEN 200 AND 599),
    headers jsonb NOT NULL DEFAULT '{}'::jsonb,
    body text NOT NULL,
    validated_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    CHECK (validated_at < expires_at)
);
CREATE INDEX canary_templates_route_idx ON canary_templates (route_pattern, expires_at DESC);

CREATE TABLE canary_triage (
    id bigserial PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    session_hash text NOT NULL,
    source text NOT NULL CHECK (source IN ('verified', 'fallback', 'escalated')),
    evidence_ids jsonb NOT NULL,
    summary text NOT NULL
);
CREATE INDEX canary_triage_session_idx ON canary_triage (session_hash, created_at DESC);

-- Last validated IP intelligence response, retained across proxy restarts.
CREATE TABLE intel_snapshot (
    id boolean PRIMARY KEY CHECK (id),
    body text NOT NULL,
    etag text,
    fetched_at timestamptz NOT NULL
);

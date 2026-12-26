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

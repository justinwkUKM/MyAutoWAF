-- Optional Lesson 10 exercise. Separate from the proxy's observation tables.
CREATE TABLE IF NOT EXISTS incident_links (
    zone text NOT NULL,
    first_id text NOT NULL,
    second_id text NOT NULL,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    evidence jsonb NOT NULL,
    PRIMARY KEY (zone, first_id, second_id, created_at),
    CHECK (first_id < second_id AND created_at < expires_at)
);

INSERT INTO incident_links VALUES (
    'shop.test', 'inc-1', 'inc-2', '2026-01-08 10:40+00', '2026-01-08 16:40+00',
    '{"source":"corroborated_route_error_overlap","routes":["/search","/products/{id}"],"error":"4xx"}'
) ON CONFLICT DO NOTHING;

SELECT first_id, second_id, evidence FROM incident_links
WHERE zone = 'shop.test'
  AND created_at <= '2026-01-08 11:40+00' AND '2026-01-08 11:40+00' < expires_at;

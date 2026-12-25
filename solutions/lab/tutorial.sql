CREATE SCHEMA IF NOT EXISTS tutorial;
CREATE TABLE IF NOT EXISTS tutorial.events (
    zone text NOT NULL,
    event_id bigint NOT NULL,
    ts timestamptz NOT NULL,
    status smallint NOT NULL CHECK (status BETWEEN 100 AND 599),
    cohort text NOT NULL,
    PRIMARY KEY (zone, event_id)
);
CREATE INDEX IF NOT EXISTS events_zone_time
    ON tutorial.events (zone, ts);

-- Seven days of history plus the first window on day eight.
INSERT INTO tutorial.events
SELECT z.zone, w * 1000 + n,
       timestamptz '2026-01-01 00:00+00'
           + w * interval '10 minutes' + n * interval '1 second',
       CASE WHEN z.zone = 'shop.test' AND n > 20 THEN 404 ELSE 200 END,
       CASE WHEN z.zone = 'shop.test' AND n > 20 THEN 'group-x' ELSE 'regular' END
FROM (VALUES ('shop.test', 20), ('docs.test', 120)) AS z(zone, usual)
CROSS JOIN generate_series(0, 1008) AS windows(w)
CROSS JOIN LATERAL generate_series(1,
    CASE WHEN w = 1008 THEN 120 ELSE z.usual END
) AS requests(n)
ON CONFLICT (zone, event_id) DO NOTHING;

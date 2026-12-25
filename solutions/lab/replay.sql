WITH sample AS (
    SELECT ts >= timestamptz '2026-01-08 00:00+00' AS recent,
           cohort = 'group-x' AS suspect
    FROM tutorial.events
    WHERE zone = 'shop.test'
      AND ts >= timestamptz '2026-01-01 00:00+00'
      AND ts <  timestamptz '2026-01-08 00:10+00'
), candidates AS (
    SELECT rule, recent, suspect,
           (rule = 'whole-site' OR suspect) AS hit
    FROM sample CROSS JOIN (VALUES ('group-x'), ('whole-site')) AS r(rule)
)
SELECT rule,
       count(*) FILTER (WHERE recent AND suspect AND hit) AS covered,
       count(*) FILTER (WHERE recent AND NOT suspect AND hit) AS other_now,
       count(*) FILTER (WHERE NOT recent AND hit) AS prior_hits,
       count(*) FILTER (WHERE NOT recent) AS prior_total
FROM candidates GROUP BY rule ORDER BY rule;

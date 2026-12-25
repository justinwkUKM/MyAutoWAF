import os
from statistics import median
import psycopg

query = """
SELECT zone, date_bin('10 minutes', ts,
       timestamptz '2026-01-01 00:00+00') AS bucket,
       count(*), count(*) FILTER (WHERE status >= 400)
FROM tutorial.events
GROUP BY zone, bucket ORDER BY zone, bucket
"""


def report():
    groups = {}
    with psycopg.connect(
        host="127.0.0.1",
        port=55432,
        dbname="myautowaf",
        user="lab",
        password=os.environ["POSTGRES_PASSWORD"],
    ) as db:
        for zone, ts, total, errors in db.execute(query):
            groups.setdefault(zone, []).append((ts, total, errors))
    for zone, rows in groups.items():
        assert len(rows) == 1009, "Check the tutorial data"
        _, total, errors = rows[-1]
        usual = median(row[1] for row in rows[:-1])
        flag = total >= 3 * usual and errors / total >= 0.5
        yield zone, usual, total, errors, "REVIEW" if flag else "QUIET"


if __name__ == "__main__":
    for row in report():
        print(*row)

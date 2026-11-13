import datetime as dt

import psycopg
from dateutil.relativedelta import relativedelta
from psycopg import sql

from . import config

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS readings (
    ts timestamptz NOT NULL,
    sensor_id text NOT NULL,
    metric text NOT NULL,
    value double precision NOT NULL,
    unit text NOT NULL
) PARTITION BY RANGE (ts);

CREATE UNIQUE INDEX IF NOT EXISTS readings_dedup_idx ON readings (ts, sensor_id, metric);

CREATE TABLE IF NOT EXISTS anomalies (
    id bigserial PRIMARY KEY,
    ts timestamptz NOT NULL,
    sensor_id text NOT NULL,
    metric text NOT NULL,
    observed double precision NOT NULL,
    expected double precision NOT NULL,
    zscore double precision NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    run_ts timestamptz PRIMARY KEY,
    day date NOT NULL,
    content text NOT NULL
);
"""


def connect():
    return psycopg.connect(**config.db_conninfo())


def init_schema(conn=None):
    own = conn is None
    conn = conn or connect()
    try:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
        ensure_partitions(conn)
        conn.commit()
    finally:
        if own:
            conn.close()


def ensure_partitions(conn, from_months=-1, to_months=3):
    current = dt.date.today().replace(day=1)
    with conn.cursor() as cur:
        for offset in range(from_months, to_months + 1):
            month_start = current + relativedelta(months=offset)
            month_end = month_start + relativedelta(months=1)
            table = f"readings_y{month_start:%Y_%m}"
            cur.execute(
                sql.SQL("CREATE TABLE IF NOT EXISTS {} PARTITION OF readings "
                        "FOR VALUES FROM ({}) TO ({})").format(
                    sql.Identifier(table),
                    sql.Literal(month_start),
                    sql.Literal(month_end),
                )
            )


def insert_batch(conn, rows):
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO readings (ts, sensor_id, metric, value, unit) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (ts, sensor_id, metric) DO NOTHING",
            rows,
        )


INSERT_NEW_READINGS_SQL = """
WITH input AS (
    SELECT *
    FROM unnest(%s::timestamptz[], %s::text[], %s::text[], %s::float8[], %s::text[])
        WITH ORDINALITY AS r(ts, sensor_id, metric, value, unit, idx)
), inserted AS (
    INSERT INTO readings (ts, sensor_id, metric, value, unit)
    SELECT ts, sensor_id, metric, value, unit FROM input ORDER BY idx
    ON CONFLICT (ts, sensor_id, metric) DO NOTHING
    RETURNING ts, sensor_id, metric
)
SELECT min(input.idx)
FROM input JOIN inserted USING (ts, sensor_id, metric)
GROUP BY input.ts, input.sensor_id, input.metric
"""


def insert_new_readings(conn, rows):
    """Insert readings and return the 0-based positions of rows that were not stored before."""
    if not rows:
        return set()
    columns = [list(column) for column in zip(*rows)]
    with conn.cursor() as cur:
        cur.execute(INSERT_NEW_READINGS_SQL, columns)
        return {idx - 1 for (idx,) in cur.fetchall()}


def insert_anomalies(conn, rows):
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO anomalies (ts, sensor_id, metric, observed, expected, zscore) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            rows,
        )

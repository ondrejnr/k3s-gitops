import datetime as dt
import json
import signal
import time

import redis

from . import config, db
from .detect import SeriesStats, detect

CONSUMER = "telemetry-worker"
BATCH = 200
# Entries that a crashed run read but never acknowledged stay pending in the group
# and are never returned by ">" again; claim them back once they are this idle.
RECLAIM_MIN_IDLE_MS = 60_000
RECLAIM_INTERVAL_S = 60
# init_schema creates partitions up to three months ahead; refresh them daily so a long-running
# worker never meets a month without a partition.
PARTITION_INTERVAL_S = 24 * 60 * 60
DEAD_LETTER_MAXLEN = 1000


def _parse_entry(fields):
    return (
        dt.datetime.fromisoformat(fields["ts"]),
        fields["sensor_id"],
        fields["metric"],
        float(fields["value"]),
        fields["unit"],
    )


def _dead_letter(client, entry_id, fields, exc):
    client.xadd(
        config.DEAD_LETTER_STREAM,
        {"source_id": entry_id, "error": repr(exc), "payload": json.dumps(fields)},
        maxlen=DEAD_LETTER_MAXLEN,
        approximate=True,
    )
    print(f"moved malformed entry {entry_id} to {config.DEAD_LETTER_STREAM}: {exc!r}", flush=True)


def process_entries(client, conn, stats, entries, live=True):
    """Store a batch, run detection only on readings stored for the first time, then acknowledge it.

    A redelivered entry whose reading is already stored was handled by an earlier
    delivery, so it creates no second anomaly row.
    """
    points = []
    for entry_id, fields in entries:
        try:
            points.append(_parse_entry(fields))
        except (KeyError, TypeError, ValueError) as exc:
            _dead_letter(client, entry_id, fields, exc)

    new_positions = db.insert_new_readings(conn, points)
    detected = []
    for position, (ts, sensor_id, metric, value, _unit) in enumerate(points):
        if position not in new_positions:
            continue
        series = stats.setdefault((sensor_id, metric), SeriesStats())
        series.update(value)
        z, is_anomaly = detect(series, value)
        if is_anomaly:
            detected.append((ts, sensor_id, metric, value, round(series.mean, 2), round(z, 2)))
    if detected:
        db.insert_anomalies(conn, detected)
    conn.commit()

    if live and points:
        client.set("telemetry:last_processed", points[-1][0].isoformat())
    if detected:
        if live:
            client.set("telemetry:last_anomaly", detected[-1][0].isoformat())
        print(f"{len(detected)} anomalies, latest at {detected[-1][0].isoformat()}", flush=True)
    if entries:
        client.xack(config.STREAM, config.GROUP, *[entry_id for entry_id, _ in entries])


def reclaim_stale(client, conn, stats, min_idle_ms=RECLAIM_MIN_IDLE_MS):
    """Process entries delivered earlier (to any consumer) but not acknowledged for min_idle_ms."""
    start = "0-0"
    recovered = 0
    while True:
        response = client.xautoclaim(
            config.STREAM, config.GROUP, CONSUMER, min_idle_ms, start_id=start, count=BATCH
        )
        start, entries = response[0], response[1]
        deleted = response[2] if len(response) > 2 else []
        entries = [(entry_id, fields) for entry_id, fields in entries if entry_id is not None]
        if entries:
            process_entries(client, conn, stats, entries, live=False)
            recovered += len(entries)
        if deleted:
            print(f"dropped {len(deleted)} pending entries that were trimmed from the stream", flush=True)
        if start == "0-0":
            break
    if recovered:
        print(f"recovered {recovered} unacknowledged entries", flush=True)
    return recovered


def main():
    client = redis.Redis.from_url(config.REDIS_URL, decode_responses=True)
    try:
        client.xgroup_create(config.STREAM, config.GROUP, id="0", mkstream=True)
    except redis.exceptions.ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise

    conn = db.connect()
    db.init_schema(conn)

    stats = {}
    stopping = False

    def _stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    next_reclaim = 0.0
    next_partitions = time.monotonic() + PARTITION_INTERVAL_S
    while not stopping:
        if time.monotonic() >= next_partitions:
            db.ensure_partitions(conn)
            conn.commit()
            next_partitions = time.monotonic() + PARTITION_INTERVAL_S
        if time.monotonic() >= next_reclaim:
            reclaim_stale(client, conn, stats)
            next_reclaim = time.monotonic() + RECLAIM_INTERVAL_S
        response = client.xreadgroup(
            config.GROUP, CONSUMER, {config.STREAM: ">"}, count=BATCH, block=5000
        )
        for _stream, entries in response:
            if entries:
                process_entries(client, conn, stats, entries)
        time.sleep(0.2)

    conn.close()


if __name__ == "__main__":
    main()

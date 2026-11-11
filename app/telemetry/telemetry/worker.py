import datetime as dt
import signal
import time

import redis

from . import config, db
from .detect import SeriesStats, detect


def _parse_entries(entries):
    points = []
    for entry_id, fields in entries:
        points.append(
            (
                dt.datetime.fromisoformat(fields["ts"]),
                fields["sensor_id"],
                fields["metric"],
                float(fields["value"]),
                fields["unit"],
            )
        )
    return points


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

    while not stopping:
        response = client.xreadgroup(
            config.GROUP, "telemetry-worker", {config.STREAM: ">"}, count=200, block=5000
        )
        for _stream, entries in response:
            points = _parse_entries(entries)
            detected = []
            for ts, sensor_id, metric, value, unit in points:
                series = stats.setdefault((sensor_id, metric), SeriesStats())
                series.update(value)
                z, is_anomaly = detect(series, value)
                if is_anomaly:
                    detected.append((ts, sensor_id, metric, value, round(series.mean, 2), round(z, 2)))
            if points:
                db.insert_batch(conn, points)
                conn.commit()
                client.set("telemetry:last_processed", points[-1][0].isoformat())
            if detected:
                db.insert_anomalies(conn, detected)
                conn.commit()
                client.set("telemetry:last_anomaly", detected[-1][0].isoformat())
                print(f"{len(detected)} anomalies, latest at {detected[-1][0].isoformat()}", flush=True)
            if entries:
                client.xack(config.STREAM, config.GROUP, *[entry_id for entry_id, _ in entries])
        time.sleep(0.2)

    conn.close()


if __name__ == "__main__":
    main()

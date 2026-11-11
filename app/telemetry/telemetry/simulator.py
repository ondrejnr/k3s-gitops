import argparse
import datetime as dt
import math
import random
import time

import httpx

from . import config, db

SENSORS = {
    "server-room": {"base": 21.0},
    "office": {"base": 22.5},
    "workshop": {"base": 19.0},
}
METRICS = [
    ("temperature", "degC"),
    ("humidity", "percent"),
    ("co2", "ppm"),
    ("pressure", "hPa"),
]

ANOMALY_CHANCE = 0.0015
ANOMALY_DURATION_S = 300


def _daily_phase(ts):
    seconds = ts.hour * 3600 + ts.minute * 60 + ts.second
    return seconds / 86400.0


def sample_value(sensor, metric, ts, rng):
    base = SENSORS[sensor]["base"]
    phase = _daily_phase(ts)
    slow = math.sin(ts.timestamp() / 86400.0)
    if metric == "temperature":
        value = base + 3.0 * math.sin(2 * math.pi * (phase - 0.25)) + rng.gauss(0, 0.4) + 0.4 * slow
    elif metric == "humidity":
        value = 45.0 + 10.0 * math.sin(2 * math.pi * phase) + rng.gauss(0, 1.5)
    elif metric == "co2":
        value = 480.0 + 180.0 * max(0.0, math.sin(2 * math.pi * phase - 1.0)) + rng.gauss(0, 15.0)
    else:
        value = 1013.0 + 2.0 * math.sin(2 * math.pi * phase) + rng.gauss(0, 0.8)
    return round(value, 2)


def _anomaly_offset(metric):
    if metric == "temperature":
        return 8.0
    if metric == "humidity":
        return -25.0
    if metric == "co2":
        return 900.0
    return 0.0


def generate_points_at(ts, rng, anomaly_state):
    points = []
    for sensor in SENSORS:
        for metric, unit in METRICS:
            value = sample_value(sensor, metric, ts, rng)
            key = (sensor, metric)
            if key not in anomaly_state and rng.random() < ANOMALY_CHANCE:
                anomaly_state[key] = ANOMALY_DURATION_S
            if anomaly_state.get(key, 0) > 0:
                value += _anomaly_offset(metric)
            points.append(
                {
                    "ts": ts.isoformat(),
                    "sensor_id": sensor,
                    "metric": metric,
                    "value": round(value, 2),
                    "unit": unit,
                }
            )
    return points


def backfill(days, interval_s, seed=7):
    conn = db.connect()
    db.init_schema(conn)
    rng = random.Random(seed)
    anomaly_state = {}
    end = dt.datetime.now(dt.timezone.utc)
    start = end - dt.timedelta(days=days)
    step = dt.timedelta(seconds=interval_s * 500)
    total = 0
    cursor = start
    while cursor < end:
        segment_end = min(cursor + step, end)
        rows = []
        t = cursor
        while t < segment_end:
            for point in generate_points_at(t, rng, anomaly_state):
                rows.append((t, point["sensor_id"], point["metric"], point["value"], point["unit"]))
            t += dt.timedelta(seconds=interval_s)
        db.insert_batch(conn, rows)
        conn.commit()
        total += len(rows)
        print(f"backfilled {total} rows through {segment_end:%Y-%m-%d %H:%M} UTC", flush=True)
        cursor = segment_end
    conn.close()
    print(f"backfill complete: {total} rows", flush=True)


def live(interval_s):
    rng = random.Random()
    anomaly_state = {}
    with httpx.Client(timeout=10) as client:
        while True:
            ts = dt.datetime.now(dt.timezone.utc)
            points = generate_points_at(ts, rng, anomaly_state)
            response = client.post(f"{config.INGEST_URL}/ingest", json={"points": points})
            response.raise_for_status()
            print(f"sent {len(points)} points at {ts:%H:%M:%S} UTC", flush=True)
            time.sleep(interval_s)


def main():
    parser = argparse.ArgumentParser(prog="telemetry.simulator")
    sub = parser.add_subparsers(dest="command", required=True)
    back = sub.add_parser("backfill", help="generate historical data directly into the database")
    back.add_argument("--days", type=int, default=30)
    back.add_argument("--interval", type=int, default=60)
    live_parser = sub.add_parser("live", help="stream live data into the ingester")
    live_parser.add_argument("--interval", type=int, default=10)
    args = parser.parse_args()
    if args.command == "backfill":
        backfill(args.days, args.interval)
    else:
        live(args.interval)


if __name__ == "__main__":
    main()

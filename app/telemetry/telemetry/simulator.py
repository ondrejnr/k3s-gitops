import argparse
import datetime as dt
import json
import math
import os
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

LIVE_INTERVAL_S = 10
ANOMALIES_PER_DAY = 2.0
ANOMALY_DURATION_S = 300
# Liveness probes check the mtime of this file; a hung simulator stops refreshing it.
HEARTBEAT_PATH = "/tmp/telemetry-simulator-hb"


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


def _start_chance(interval_s):
    return ANOMALIES_PER_DAY * interval_s / 86400.0


def generate_points_at(ts, rng, anomaly_state, interval_s=LIVE_INTERVAL_S):
    """Generate one point per series; anomaly_state maps a series to when its anomaly ends."""
    start_chance = _start_chance(interval_s)
    points = []
    for sensor in SENSORS:
        for metric, unit in METRICS:
            value = sample_value(sensor, metric, ts, rng)
            key = (sensor, metric)
            # Always draw, so the random stream does not depend on the anomaly state.
            roll = rng.random()
            ends_at = anomaly_state.get(key)
            if ends_at is not None and ts >= ends_at:
                del anomaly_state[key]
                ends_at = None
            if ends_at is None and roll < start_chance:
                ends_at = ts + dt.timedelta(seconds=ANOMALY_DURATION_S)
                anomaly_state[key] = ends_at
            if ends_at is not None:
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
            for point in generate_points_at(t, rng, anomaly_state, interval_s):
                rows.append((t, point["sensor_id"], point["metric"], point["value"], point["unit"]))
            t += dt.timedelta(seconds=interval_s)
        db.insert_batch(conn, rows)
        conn.commit()
        total += len(rows)
        print(f"backfilled {total} rows through {segment_end:%Y-%m-%d %H:%M} UTC", flush=True)
        cursor = segment_end
    conn.close()
    print(f"backfill complete: {total} rows", flush=True)


def _beat():
    """Refresh the liveness heartbeat; a hung simulator stops touching this file."""
    try:
        with open(HEARTBEAT_PATH, "a"):
            os.utime(HEARTBEAT_PATH, None)
    except OSError:
        pass


def live(interval_s):
    rng = random.Random()
    anomaly_state = {}
    # Retry transient transport errors and 5xx: an ingester restart (e.g. while
    # redis is recreated) must not crash the simulator.
    transport = httpx.HTTPTransport(retries=3)
    with httpx.Client(timeout=10, transport=transport) as client:
        while True:
            _beat()
            ts = dt.datetime.now(dt.timezone.utc)
            points = generate_points_at(ts, rng, anomaly_state, interval_s)
            try:
                response = client.post(f"{config.INGEST_URL}/ingest", json={"points": points})
                response.raise_for_status()
                print(f"sent {len(points)} points at {ts:%H:%M:%S} UTC", flush=True)
            except httpx.HTTPError as exc:
                print(f"ingest failed, will retry next interval: {exc!r}", flush=True)
            time.sleep(interval_s)


def live_mqtt(interval_s):
    """Publish live points as MQTT messages (industrial ingestion style)."""
    import paho.mqtt.client as mqtt

    rng = random.Random()
    anomaly_state = {}
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="telemetry-simulator")
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect(config.MQTT_HOST, int(config.MQTT_PORT), keepalive=60)
    client.loop_start()
    try:
        while True:
            _beat()
            ts = dt.datetime.now(dt.timezone.utc)
            points = generate_points_at(ts, rng, anomaly_state, interval_s)
            for point in points:
                # One MQTT topic per sensor/metric: lab/sensors/<sensor>/<metric>
                topic = f"{config.MQTT_TOPIC_PREFIX}/{point['sensor_id']}/{point['metric']}"
                payload = json.dumps(
                    {
                        "ts": point["ts"],
                        "sensor_id": point["sensor_id"],
                        "metric": point["metric"],
                        "value": point["value"],
                        "unit": point["unit"],
                    }
                )
                info = client.publish(topic, payload, qos=1)
                if info.rc != mqtt.MQTT_ERR_SUCCESS:
                    print(f"publish failed for {topic}: rc={info.rc}", flush=True)
            print(f"published {len(points)} points at {ts:%H:%M:%S} UTC", flush=True)
            time.sleep(interval_s)
    finally:
        client.loop_stop()
        client.disconnect()


def main():
    parser = argparse.ArgumentParser(prog="telemetry.simulator")
    sub = parser.add_subparsers(dest="command", required=True)
    back = sub.add_parser("backfill", help="generate historical data directly into the database")
    back.add_argument("--days", type=int, default=30)
    back.add_argument("--interval", type=int, default=60)
    live_parser = sub.add_parser("live", help="stream live data into the ingester")
    live_parser.add_argument("--interval", type=int, default=LIVE_INTERVAL_S)
    mqtt_parser = sub.add_parser("live-mqtt", help="publish live data as MQTT messages")
    mqtt_parser.add_argument("--interval", type=int, default=LIVE_INTERVAL_S)
    args = parser.parse_args()
    if args.command == "backfill":
        backfill(args.days, args.interval)
    elif args.command == "live-mqtt":
        live_mqtt(args.interval)
    else:
        live(args.interval)


if __name__ == "__main__":
    main()

import datetime as dt
import json
import os
import queue
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse

from . import config, db

# Served under the /telemetry-dashboard sub-path behind the lab ingress.
ROOT_PATH = os.environ.get("ROOT_PATH", "")
app = FastAPI(title="lab-telemetry-api", docs_url=None, redoc_url=None, root_path=ROOT_PATH)

_STATIC = Path(__file__).parent / "static"

# Live MQTT points are pushed here by the background subscriber thread and
# consumed by the SSE endpoint; one queue per connected browser.
_sse_queues: list[queue.Queue] = []
_sse_lock = threading.Lock()


def _broadcast(point: dict):
    with _sse_lock:
        for q in _sse_queues:
            q.put(point)


@app.get("/healthz")
def healthz():
    return "ok"


@app.get("/")
def index():
    return FileResponse(_STATIC / "index.html")


@app.get("/api/sensors")
def sensors():
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT sensor_id, count(*) AS points, min(ts), max(ts) "
                "FROM readings GROUP BY sensor_id ORDER BY sensor_id"
            )
            rows = [
                {
                    "sensor_id": r[0],
                    "points": r[1],
                    "first_ts": r[2].isoformat(),
                    "last_ts": r[3].isoformat(),
                }
                for r in cur.fetchall()
            ]
        return {"sensors": rows}
    finally:
        conn.close()


@app.get("/api/latest")
def latest(sensor_id: str | None = None, metric: str | None = None):
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            # LATERAL picks the newest row per (sensor_id, metric) through the
            # dedup index; DISTINCT ON over the whole partitioned table was
            # too slow with millions of rows.
            sql = (
                "SELECT s.sensor_id, s.metric, r.value, r.unit, r.ts "
                "FROM (SELECT DISTINCT sensor_id, metric FROM readings) s "
                "CROSS JOIN LATERAL ("
                "  SELECT value, unit, ts FROM readings r2 "
                "  WHERE r2.sensor_id = s.sensor_id AND r2.metric = s.metric "
                "  ORDER BY r2.ts DESC LIMIT 1"
                ") r "
            )
            args = []
            if sensor_id:
                sql += "WHERE s.sensor_id = %s "
                args.append(sensor_id)
            if metric:
                sql += ("AND s.metric = %s " if sensor_id else "WHERE s.metric = %s ")
                args.append(metric)
            sql += "ORDER BY s.sensor_id, s.metric"
            cur.execute(sql, args)
            rows = [
                {
                    "sensor_id": r[0],
                    "metric": r[1],
                    "value": r[2],
                    "unit": r[3],
                    "ts": r[4].isoformat(),
                }
                for r in cur.fetchall()
            ]
        return {"latest": rows}
    finally:
        conn.close()


@app.get("/api/history")
def history(
    sensor_id: str = Query(...),
    metric: str = Query(...),
    hours: int = Query(24, ge=1, le=720),
):
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT ts, value, unit FROM readings "
                "WHERE sensor_id = %s AND metric = %s AND ts >= %s "
                "ORDER BY ts",
                (sensor_id, metric, since),
            )
            rows = [
                {"ts": r[0].isoformat(), "value": r[2], "unit": r[1]}
                for r in cur.fetchall()
            ]
        return {"series": rows}
    finally:
        conn.close()


@app.get("/api/summary")
def summary(sensor_id: str = Query(...), metric: str = Query(...), hours: int = Query(24, ge=1, le=720)):
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT min(value), max(value), avg(value), count(*) "
                "FROM readings WHERE sensor_id = %s AND metric = %s AND ts >= %s",
                (sensor_id, metric, since),
            )
            r = cur.fetchone()
        return {
            "sensor_id": sensor_id,
            "metric": metric,
            "hours": hours,
            "min": r[0],
            "max": r[1],
            "avg": round(r[2], 3) if r[2] is not None else None,
            "points": r[3],
        }
    finally:
        conn.close()


@app.get("/api/live")
def live():
    """Server-Sent Events stream of live MQTT sensor points."""

    def gen():
        q: queue.Queue = queue.Queue(maxsize=200)
        with _sse_lock:
            _sse_queues.append(q)
        try:
            yield "retry: 5000\n\n"
            while True:
                try:
                    point = q.get(timeout=config.SSE_HEARTBEAT)
                    yield f"data: {json.dumps(point)}\n\n"
                except queue.Empty:
                    yield ": heartbeat\n\n"
        finally:
            with _sse_lock:
                if q in _sse_queues:
                    _sse_queues.remove(q)

    return StreamingResponse(gen(), media_type="text/event-stream")


def _start_mqtt_subscriber():
    """Subscribe to the sensor topics and broadcast each point to SSE clients."""
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        print("paho-mqtt not installed; live stream disabled", flush=True)
        return

    def on_connect(client, userdata, flags, reason_code, properties):
        topic = f"{config.MQTT_TOPIC_PREFIX}/#"
        client.subscribe(topic, qos=1)
        print(f"mqtt subscriber connected, listening on {topic}", flush=True)

    def on_message(client, userdata, msg):
        try:
            point = json.loads(msg.payload)
            _broadcast(point)
        except (json.JSONDecodeError, KeyError, ValueError) as exc:
            print(f"live forward failed for {msg.topic}: {exc!r}", flush=True)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="telemetry-api-live")
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    try:
        client.connect(config.MQTT_HOST, int(config.MQTT_PORT), keepalive=60)
    except OSError as exc:
        print(f"mqtt connect failed ({exc!r}); will keep retrying in background", flush=True)
    client.loop_start()
    app.state.mqtt_client = client


def main():
    _start_mqtt_subscriber()
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()

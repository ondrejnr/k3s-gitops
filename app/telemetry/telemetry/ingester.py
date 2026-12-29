import datetime as dt
import json
import threading

import redis
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import config, db

app = FastAPI(title="lab-telemetry-ingester", docs_url=None, redoc_url=None)


class Point(BaseModel):
    ts: dt.datetime
    sensor_id: str
    metric: str
    value: float = Field(ge=-1000, le=100000)
    unit: str


class Batch(BaseModel):
    points: list[Point] = Field(min_length=1, max_length=2000)


def _redis():
    # Retry on transient redis errors (pod restart, brief unavailability) so a
    # redis recreation returns 503 instead of crashing the ingester.
    return redis.Redis.from_url(
        config.REDIS_URL,
        decode_responses=True,
        socket_timeout=10,
        socket_connect_timeout=10,
        retry_on_timeout=True,
        health_check_interval=30,
        retry=redis.retry.Retry(redis.backoff.ExponentialBackoff(cap=10, base=1), retries=3),
    )


@app.post("/ingest")
def ingest(batch: Batch):
    client = _redis()
    pipe = client.pipeline(transaction=False)
    for point in batch.points:
        pipe.xadd(
            config.STREAM,
            {
                "ts": point.ts.isoformat(),
                "sensor_id": point.sensor_id,
                "metric": point.metric,
                "value": str(point.value),
                "unit": point.unit,
            },
            maxlen=100000,
            approximate=True,
        )
    try:
        pipe.execute()
    except redis.exceptions.RedisError as exc:
        raise HTTPException(status_code=503, detail=f"redis unavailable: {exc!r}") from exc
    return {"accepted": len(batch.points)}


@app.get("/healthz")
def healthz():
    return "ok"


@app.get("/anomalies")
def anomalies(limit: int = 50):
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT ts, sensor_id, metric, observed, expected, zscore "
                "FROM anomalies ORDER BY ts DESC LIMIT %s",
                (limit,),
            )
            rows = [
                {
                    "ts": row[0].isoformat(),
                    "sensor_id": row[1],
                    "metric": row[2],
                    "observed": row[3],
                    "expected": row[4],
                    "zscore": round(row[5], 2),
                }
                for row in cur.fetchall()
            ]
        return {"anomalies": rows}
    finally:
        conn.close()


def main():
    _start_mqtt_subscriber()
    uvicorn.run(app, host="0.0.0.0", port=8000)


def _start_mqtt_subscriber():
    """Subscribe to the sensor topics and push each message into the Redis stream.

    Runs in a background thread next to the HTTP server so both ingestion
    paths share the same Redis stream and downstream worker.
    """
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        print("paho-mqtt not installed; MQTT ingestion disabled", flush=True)
        return

    def on_connect(client, userdata, flags, reason_code, properties):
        topic = f"{config.MQTT_TOPIC_PREFIX}/#"
        client.subscribe(topic, qos=1)
        print(f"mqtt subscriber connected, listening on {topic}", flush=True)

    def on_message(client, userdata, msg):
        try:
            point = json.loads(msg.payload)
            client_redis = _redis()
            client_redis.xadd(
                config.STREAM,
                {
                    "ts": point["ts"],
                    "sensor_id": point["sensor_id"],
                    "metric": point["metric"],
                    "value": str(point["value"]),
                    "unit": point["unit"],
                },
                maxlen=100000,
                approximate=True,
            )
        except (json.JSONDecodeError, KeyError, ValueError, redis.exceptions.RedisError) as exc:
            print(f"mqtt ingest failed for {msg.topic}: {exc!r}", flush=True)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="telemetry-ingester")
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    try:
        client.connect(config.MQTT_HOST, int(config.MQTT_PORT), keepalive=60)
    except OSError as exc:
        print(f"mqtt connect failed ({exc!r}); will keep retrying in background", flush=True)
    client.loop_start()
    # Keep a reference so the client is not garbage-collected.
    app.state.mqtt_client = client


if __name__ == "__main__":
    main()

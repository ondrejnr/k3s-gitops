import datetime as dt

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
    uvicorn.run(app, host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()

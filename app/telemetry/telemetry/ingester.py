import datetime as dt

import redis
import uvicorn
from fastapi import FastAPI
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
    return redis.Redis.from_url(config.REDIS_URL, decode_responses=True)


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
    pipe.execute()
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

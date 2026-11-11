import datetime as dt
import os

from prefect import flow, get_run_logger, task
from prefect.schedules import Cron

from . import config, db


@task(name="ensure-partitions")
def ensure_partitions():
    conn = db.connect()
    try:
        db.ensure_partitions(conn)
        conn.commit()
    finally:
        conn.close()
    return "partitions ensured"


@task(name="daily-report")
def daily_report():
    day = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)).date()
    start = dt.datetime.combine(day, dt.time.min, tzinfo=dt.timezone.utc)
    end = start + dt.timedelta(days=1)
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*), min(ts), max(ts) FROM readings WHERE ts >= %s AND ts < %s",
                (start, end),
            )
            count, low, high = cur.fetchone()
            cur.execute(
                "SELECT count(*) FROM anomalies WHERE ts >= %s AND ts < %s",
                (start, end),
            )
            anomaly_count = cur.fetchone()[0]
            cur.execute(
                "SELECT sensor_id, metric, round(avg(value)::numeric, 2) FROM readings "
                "WHERE ts >= %s AND ts < %s GROUP BY 1, 2 ORDER BY 1, 2",
                (start, end),
            )
            averages = cur.fetchall()
        lines = [
            f"# Telemetry report {day}",
            "",
            f"- readings: {count}",
            f"- window: {low} -> {high}",
            f"- anomalies: {anomaly_count}",
            "",
            "## Daily averages",
            "",
        ]
        for sensor_id, metric, avg in averages:
            lines.append(f"- {sensor_id}/{metric}: {avg}")
        content = "\n".join(lines)
        os.makedirs(config.REPORTS_DIR, exist_ok=True)
        path = os.path.join(config.REPORTS_DIR, f"daily-{day}.md")
        with open(path, "w", encoding="utf-8") as report_file:
            report_file.write(content)
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO reports (run_ts, day, content) VALUES (%s, %s, %s) "
                "ON CONFLICT (run_ts) DO UPDATE SET day = EXCLUDED.day, content = EXCLUDED.content",
                (dt.datetime.now(dt.timezone.utc), day, content),
            )
        conn.commit()
        return {"readings": count, "anomalies": anomaly_count, "report": path}
    finally:
        conn.close()


@flow(name="telemetry-analytics", log_prints=True)
def analytics():
    logger = get_run_logger()
    logger.info("ensuring partitions")
    ensure_partitions()
    result = daily_report()
    logger.info(f"report finished: {result}")
    return result


if __name__ == "__main__":
    analytics.serve(
        name="telemetry-analytics",
        schedules=[Cron("30 6 * * *", timezone="Europe/Prague")],
    )

import math
import random

from telemetry.detect import SeriesStats, detect
from telemetry.simulator import METRICS, SENSORS, generate_points_at


def test_detect_flags_large_deviation():
    stats = SeriesStats()
    for value in [20.0] * 50:
        stats.update(value)
    z, is_anomaly = detect(stats, 28.0)
    assert is_anomaly
    assert z > 3.5


def test_detect_ignores_normal_values():
    stats = SeriesStats()
    for value in [20.0, 20.5, 19.5] * 30:
        stats.update(value)
    z, is_anomaly = detect(stats, 20.1)
    assert not is_anomaly
    assert abs(z) < 3.5


def test_detect_needs_minimum_samples():
    stats = SeriesStats()
    stats.update(20.0)
    stats.update(40.0)
    z, is_anomaly = detect(stats, 100.0)
    assert not is_anomaly


def test_constant_series_has_zero_zscore():
    stats = SeriesStats()
    for value in [5.0] * 20:
        stats.update(value)
    z, is_anomaly = detect(stats, 5.0)
    assert z == 0.0


def test_generator_produces_plausible_values():
    import datetime as dt

    rng = random.Random(42)
    points = generate_points_at(dt.datetime(2026, 11, 11, 12, 0, tzinfo=dt.timezone.utc), rng, {})
    assert len(points) == len(SENSORS) * len(METRICS)
    for point in points:
        if point["metric"] == "temperature":
            assert 5.0 < point["value"] < 45.0
        elif point["metric"] == "humidity":
            assert 0.0 <= point["value"] <= 100.0
        elif point["metric"] == "co2":
            assert 200.0 < point["value"] < 3000.0
        else:
            assert 950.0 < point["value"] < 1100.0


def test_generator_injects_anomalies_over_a_day():
    import datetime as dt

    rng = random.Random(42)
    anomaly_state = {}
    start = dt.datetime(2026, 11, 11, 0, 0, tzinfo=dt.timezone.utc)
    spike_seen = False
    for minute in range(1440):
        ts = start + dt.timedelta(minutes=minute)
        for point in generate_points_at(ts, rng, anomaly_state):
            if point["metric"] == "temperature" and point["value"] > 30.0:
                spike_seen = True
    assert spike_seen, "expected at least one injected anomaly spike in a full day"

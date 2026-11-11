import datetime as dt
import itertools
import math
import random
import statistics

import pytest

from telemetry import simulator
from telemetry.detect import SeriesStats, detect
from telemetry.simulator import METRICS, SENSORS, generate_points_at

START = dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc)
ANOMALY_KEY = ("office", "temperature")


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


def _run(days, interval_s, seed=42):
    rng = random.Random(seed)
    state = {}
    series = {}
    for step in range(days * 86400 // interval_s):
        ts = START + dt.timedelta(seconds=step * interval_s)
        for point in generate_points_at(ts, rng, state, interval_s):
            series.setdefault((point["sensor_id"], point["metric"]), []).append(point["value"])
    return series


def _anomaly_masks(days, interval_s, monkeypatch):
    """Flag injected anomalies by diffing against a run with injection disabled (same random stream)."""
    with_anomalies = _run(days, interval_s)
    monkeypatch.setattr(simulator, "ANOMALIES_PER_DAY", 0.0)
    clean = _run(days, interval_s)
    masks = {}
    for key, values in with_anomalies.items():
        offset = simulator._anomaly_offset(key[1])
        if offset:
            masks[key] = [abs(value - base) > abs(offset) / 2 for value, base in zip(values, clean[key])]
    return masks


def test_anomalies_are_short_episodes_at_the_configured_rate(monkeypatch):
    days = 10
    interval_s = 60
    episode_steps = simulator.ANOMALY_DURATION_S // interval_s
    expected = simulator.ANOMALIES_PER_DAY * days
    masks = _anomaly_masks(days, interval_s, monkeypatch)
    assert len(masks) == len(SENSORS) * 3
    for key, mask in masks.items():
        runs = [len(list(group)) for flag, group in itertools.groupby(mask) if flag]
        assert expected / 4 <= len(runs) <= expected * 2, f"{key}: {len(runs)} episodes in {days} days"
        assert max(runs) <= 3 * episode_steps, f"{key}: anomaly lasted {max(runs)} samples"
        assert sum(mask) / len(mask) < 0.05, f"{key}: anomaly is sticky"


def test_anomaly_rate_is_per_unit_of_time_not_per_sample():
    assert simulator._start_chance(60) == pytest.approx(6 * simulator._start_chance(10))


def test_active_anomaly_ends_at_its_end_time(monkeypatch):
    monkeypatch.setattr(simulator, "ANOMALIES_PER_DAY", 0.0)
    ts = START + dt.timedelta(hours=12)
    ends_at = ts + dt.timedelta(seconds=simulator.ANOMALY_DURATION_S)

    def values(at, state):
        points = generate_points_at(at, random.Random(1), state)
        return {(point["sensor_id"], point["metric"]): point["value"] for point in points}

    clean = values(ts, {})
    during = values(ts, {ANOMALY_KEY: ends_at})
    assert during[ANOMALY_KEY] == pytest.approx(clean[ANOMALY_KEY] + simulator._anomaly_offset("temperature"), abs=0.01)
    assert {k: v for k, v in during.items() if k != ANOMALY_KEY} == {k: v for k, v in clean.items() if k != ANOMALY_KEY}

    state = {ANOMALY_KEY: ends_at}
    after = values(ends_at, state)
    assert ANOMALY_KEY not in state
    assert after == values(ends_at, {})


def test_series_can_have_another_anomaly_after_the_first_one_ended(monkeypatch):
    monkeypatch.setattr(simulator, "ANOMALIES_PER_DAY", 1e9)
    duration = dt.timedelta(seconds=simulator.ANOMALY_DURATION_S)
    rng = random.Random(1)
    state = {}
    generate_points_at(START, rng, state)
    assert state[ANOMALY_KEY] == START + duration
    generate_points_at(START + duration / 2, rng, state)
    assert state[ANOMALY_KEY] == START + duration
    generate_points_at(START + duration, rng, state)
    assert state[ANOMALY_KEY] == START + 2 * duration


def test_daily_means_stay_near_the_baseline():
    days = 5
    per_day = 1440
    series = _run(days, 60)
    for day in range(days):
        window = slice(day * per_day, (day + 1) * per_day)
        for sensor, spec in SENSORS.items():
            temperature = statistics.fmean(series[(sensor, "temperature")][window])
            assert abs(temperature - spec["base"]) < 1.0, f"{sensor} temperature on day {day}: {temperature:.1f}"
        humidity = statistics.fmean(series[("office", "humidity")][window])
        assert abs(humidity - 45.0) < 2.0, f"humidity on day {day}: {humidity:.1f}"
        co2 = statistics.fmean(series[("office", "co2")][window])
        assert abs(co2 - (480.0 + 180.0 / math.pi)) < 60.0, f"co2 on day {day}: {co2:.0f}"

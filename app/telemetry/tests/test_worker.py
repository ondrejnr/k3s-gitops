import datetime as dt

import pytest

from telemetry import config, worker
from telemetry.detect import SeriesStats

T0 = dt.datetime(2026, 11, 11, 9, 47, 53, 71000, tzinfo=dt.timezone.utc)


def _stream_key(entry_id):
    ms, seq = entry_id.split("-")
    return int(ms), int(seq)


class FakeRedis:
    """Pending entries list of one consumer group, enough for XAUTOCLAIM/XACK."""

    def __init__(self, pending=()):
        self.pending = dict(pending)
        self.streams = {}
        self.values = {}

    def xautoclaim(self, stream, group, consumer, min_idle_time, start_id="0-0", count=None):
        ids = sorted((i for i in self.pending if _stream_key(i) >= _stream_key(start_id)), key=_stream_key)
        page, rest = ids[:count], ids[count:]
        return [rest[0] if rest else "0-0", [(i, self.pending[i]) for i in page], []]

    def xack(self, stream, group, *ids):
        for entry_id in ids:
            self.pending.pop(entry_id, None)
        return len(ids)

    def xadd(self, stream, fields, maxlen=None, approximate=True):
        self.streams.setdefault(stream, []).append(fields)

    def set(self, key, value):
        self.values[key] = value


class FakeDatabase:
    """Connection plus the readings unique key (ts, sensor_id, metric)."""

    def __init__(self):
        self.readings = {}
        self.anomalies = []

    def insert_new_readings(self, _conn, rows):
        new = set()
        for position, (ts, sensor_id, metric, value, _unit) in enumerate(rows):
            if (ts, sensor_id, metric) not in self.readings:
                self.readings[(ts, sensor_id, metric)] = value
                new.add(position)
        return new

    def insert_anomalies(self, _conn, rows):
        self.anomalies.extend(rows)

    def commit(self):
        pass


@pytest.fixture
def database(monkeypatch):
    fake = FakeDatabase()
    monkeypatch.setattr(worker.db, "insert_new_readings", fake.insert_new_readings)
    monkeypatch.setattr(worker.db, "insert_anomalies", fake.insert_anomalies)
    return fake


def entry(entry_id, ts, value):
    return entry_id, {
        "ts": ts.isoformat(),
        "sensor_id": "office",
        "metric": "temperature",
        "value": str(value),
        "unit": "C",
    }


def test_reclaim_stores_and_acknowledges_every_pending_entry(monkeypatch, database):
    monkeypatch.setattr(worker, "BATCH", 2)
    pending = [entry(f"{1794390473071 + i}-0", T0 + dt.timedelta(seconds=10 * i), 20.0) for i in range(5)]
    client = FakeRedis(pending)

    assert worker.reclaim_stale(client, database, {}) == 5

    assert client.pending == {}
    assert len(database.readings) == 5
    assert "telemetry:last_processed" not in client.values


def test_redelivered_entry_does_not_create_a_second_anomaly(database):
    series = SeriesStats()
    for value in [20.0, 20.5, 19.5] * 20:
        series.update(value)
    stats = {("office", "temperature"): series}
    spike = entry("1794390473071-0", T0, 35.0)
    client = FakeRedis([spike])

    worker.process_entries(client, database, stats, [spike])
    # Committed but the ack was lost (crash): the entry comes back through XAUTOCLAIM.
    worker.process_entries(client, database, stats, [spike], live=False)

    assert len(database.anomalies) == 1
    assert client.pending == {}


def test_malformed_entry_is_dead_lettered_without_blocking_the_batch(database):
    good = entry("1794390473071-0", T0, 21.0)
    bad = ("1794390473071-1", {"ts": T0.isoformat(), "sensor_id": "office", "metric": "temperature", "unit": "C"})
    client = FakeRedis([good, bad])

    assert worker.reclaim_stale(client, database, {}) == 2

    assert list(database.readings.values()) == [21.0]
    assert client.pending == {}
    [dead] = client.streams[config.DEAD_LETTER_STREAM]
    assert dead["source_id"] == "1794390473071-1"

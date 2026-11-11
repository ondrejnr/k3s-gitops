import math


class SeriesStats:
    """Running mean and variance for a single series (Welford's algorithm)."""

    def __init__(self):
        self.count = 0
        self.mean = 0.0
        self.m2 = 0.0

    def update(self, value):
        self.count += 1
        delta = value - self.mean
        self.mean += delta / self.count
        self.m2 += delta * (value - self.mean)

    @property
    def variance(self):
        return self.m2 / (self.count - 1) if self.count > 1 else 0.0

    def zscore(self, value):
        stddev = math.sqrt(self.variance)
        if stddev < 1e-9:
            return 0.0
        return (value - self.mean) / stddev


ZSCORE_THRESHOLD = 3.5
MIN_SAMPLES = 10


def detect(stats, value, threshold=ZSCORE_THRESHOLD):
    """Return (zscore, is_anomaly) for a value relative to running stats."""
    if stats.count < MIN_SAMPLES:
        return 0.0, False
    stddev = math.sqrt(stats.variance)
    if stddev < 1e-9:
        if abs(value - stats.mean) > 1e-6:
            return 99.0, True
        return 0.0, False
    z = (value - stats.mean) / stddev
    return z, abs(z) > threshold

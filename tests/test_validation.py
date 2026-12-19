import math

from roamcheck.config import Threshold
from roamcheck.validation import validate


def test_pass_and_fail():
    m = {"packet_loss_pct": 2.0, "availability_pct": 99.0}
    checks = validate(m, {"packet_loss_pct": Threshold(max=1.0), "availability_pct": Threshold(min=98.0)})
    assert [c.passed for c in checks] == [False, True]
    assert "packet_loss_pct = 2.00" in checks[0].message


def test_min_and_max_together():
    checks = validate({"rtt_mean_ms": 5.0}, {"rtt_mean_ms": Threshold(min=1, max=10)})
    assert len(checks) == 2 and all(c.passed for c in checks)


def test_boundary_is_inclusive():
    assert validate({"jitter_ms": 3.0}, {"jitter_ms": Threshold(max=3.0)})[0].passed


def test_missing_or_nan_metric_fails():
    for metrics in ({}, {"rtt_p95_ms": math.nan}):
        (check,) = validate(metrics, {"rtt_p95_ms": Threshold(max=50)})
        assert not check.passed and check.value is None and "not measured" in check.message

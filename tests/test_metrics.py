import math

import pytest

from roamcheck.metrics import base_metrics, event_outcomes, find_outages, compute_metrics
from conftest import make_samples


def test_loss_and_availability():
    s = make_samples("..xx......")  # one 2-probe outage in 10 probes (1.0 s span)
    m = base_metrics(s)
    assert m["packet_loss_pct"] == pytest.approx(20.0)
    assert m["outage_count"] == 1
    assert m["longest_outage_ms"] == pytest.approx(200.0)
    assert m["availability_pct"] == pytest.approx(80.0)


def test_isolated_loss_is_not_an_outage():
    s = make_samples("..x..x..x.")
    assert find_outages(s, min_consecutive=2) == []
    assert base_metrics(s)["availability_pct"] == 100.0
    assert base_metrics(s)["packet_loss_pct"] == pytest.approx(30.0)


def test_outage_at_end_is_counted():
    outages = find_outages(make_samples("....xxx"), 2)
    assert len(outages) == 1 and outages[0].probes == 3
    assert outages[0].duration_ms == pytest.approx(300.0)


def test_rtt_stats_and_jitter():
    s = make_samples("....")
    s["rtt_ms"] = [10.0, 12.0, 10.0, 14.0]
    m = base_metrics(s)
    assert m["rtt_mean_ms"] == pytest.approx(11.5)
    assert m["jitter_ms"] == pytest.approx((2 + 2 + 4) / 3)


def test_all_lost_gives_nan_rtt():
    m = base_metrics(make_samples("xxxx"))
    assert math.isnan(m["rtt_mean_ms"]) and m["packet_loss_pct"] == 100.0


def test_empty_samples_rejected():
    with pytest.raises(ValueError):
        base_metrics(make_samples(""))


def test_roam_latency_requires_target_bssid():
    s = make_samples("..xxx..", bssid="new")
    s.loc[s["ok"] & (s["t"] < 0.15), "bssid"] = "old"
    ev = [{"t": 0.2, "kind": "roam", "target": "new", "source": "old"}]
    out = event_outcomes(s, ev, "roam")
    assert out[0]["success"] and out[0]["latency_ms"] == pytest.approx(300.0)


def test_roam_to_wrong_ap_counts_as_failure():
    s = make_samples("..xxx..", bssid="old")  # reconnected, but on the old AP
    ev = [{"t": 0.2, "kind": "roam", "target": "new"}]
    assert event_outcomes(s, ev, "roam")[0]["success"] is False


def test_command_error_event_is_failure():
    ev = [{"t": 0.2, "kind": "roam", "target": "new", "error": "boom"}]
    assert event_outcomes(make_samples("......", bssid="new"), ev, "roam")[0]["success"] is False


def test_compute_metrics_adds_event_stats():
    s = make_samples("..xx..xxxx..", bssid="n")
    ev = [{"t": 0.2, "kind": "roam", "target": "n"}, {"t": 0.6, "kind": "roam", "target": "n"}]
    m, outcomes = compute_metrics(s, ev, {"outage_min_probes": 2})
    assert m["roam_count"] == 2 and m["roam_success_pct"] == 100.0
    assert m["roam_latency_max_ms"] == pytest.approx(400.0)
    assert "roam" in outcomes

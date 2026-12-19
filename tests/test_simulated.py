import pytest

from roamcheck.backends import BackendError, SimulatedBackend
from roamcheck.config import SimConfig


def test_deterministic_for_same_seed(aps):
    def trace(seed):
        b = SimulatedBackend(aps, SimConfig(), seed=seed)
        out = []
        for _ in range(50):
            out.append(b.ping())
            b.sleep(0.05)
        return out
    assert trace(5) == trace(5)
    assert trace(5) != trace(6)


def test_roam_causes_outage_then_new_bssid(aps, sim_cfg):
    b = SimulatedBackend(aps, sim_cfg)
    assert b.connection_info().bssid == aps[0].bssid
    b.roam(aps[1].bssid)
    assert b.ping() is None and b.connection_info().bssid is None   # in the handoff gap
    b.sleep(1.0)
    assert b.connection_info().bssid == aps[1].bssid
    assert b.ping() is not None


def test_roam_duration_scales_with_ap_roam_ms(aps, sim_cfg):
    b = SimulatedBackend(aps, sim_cfg)
    b.roam(aps[1].bssid)
    gap = b._outage_until - b.now()
    assert 0.02 < gap < 0.3  # ~60 ms lognormal


def test_failed_roam_falls_back_to_old_ap(aps):
    b = SimulatedBackend(aps, SimConfig(roam_fail_pct=100, roam_fail_ms=1000), seed=3)
    b.roam(aps[1].bssid)
    b.sleep(1.5)
    assert b.connection_info().bssid == aps[0].bssid


def test_disconnect_reconnect(aps, sim_cfg):
    b = SimulatedBackend(aps, sim_cfg)
    b.disconnect()
    b.sleep(5)
    assert b.ping() is None and b.connection_info().bssid is None
    with pytest.raises(BackendError):
        b.roam(aps[1].bssid)
    b.reconnect()
    assert b.ping() is None            # reassociating
    b.sleep(10)
    assert b.ping() is not None


def test_unknown_bssid(aps, sim_cfg):
    with pytest.raises(BackendError):
        SimulatedBackend(aps, sim_cfg).roam("02:ff:ff:ff:ff:ff")


def test_impairment_loss_and_delay(aps, sim_cfg):
    b = SimulatedBackend(aps, sim_cfg)
    b.set_impairment(loss_pct=30, delay_ms=50)
    results = []
    for _ in range(2000):
        results.append(b.ping())
        b.sleep(0.01)
    lost = sum(r is None for r in results) / len(results)
    assert 0.25 < lost < 0.35
    assert min(r for r in results if r) > 50
    b.clear_impairment()
    assert b.impairment is None

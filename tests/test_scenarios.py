from pathlib import Path

import pytest

from roamcheck.backends import SimulatedBackend
from roamcheck.config import Scenario, Threshold, load_config
from roamcheck.scenarios import run_scenario
from conftest import EXAMPLES


def _run_all(path: Path):
    cfg = load_config(path)
    return {
        sc.name: run_scenario(sc, SimulatedBackend(cfg.aps, cfg.simulation), cfg.aps)
        for sc in cfg.scenarios
    }


def test_healthy_config_passes_everything():
    results = _run_all(EXAMPLES / "default.yaml")
    failing = {n: [c.message for c in r.checks if not c.passed] for n, r in results.items() if not r.passed}
    assert not failing, failing


def test_degraded_config_is_caught():
    results = _run_all(EXAMPLES / "degraded.yaml")
    assert not any(r.passed for r in results.values())
    failed = {c.metric for r in results.values() for c in r.checks if not c.passed}
    assert {"roam_success_pct", "roam_latency_max_ms", "reconnect_time_max_ms",
            "availability_pct", "longest_outage_ms"} <= failed


def test_roaming_records_one_event_per_roam(aps, sim_cfg):
    sc = Scenario("r", "roaming", params={"roams": 4, "dwell_s": 2.0, "probe_interval_ms": 20,
                                          "probe_timeout_s": 1.0, "outage_min_probes": 2})
    res = run_scenario(sc, SimulatedBackend(aps, sim_cfg), aps)
    assert len(res.outcomes["roam"]) == 4
    targets = [e["target"] for e in res.events]
    assert targets == [aps[1].bssid, aps[0].bssid, aps[1].bssid, aps[0].bssid]  # alternates
    assert res.metrics["roam_success_pct"] == 100.0


def test_reconnection_measures_reassociation(aps):
    from roamcheck.config import SimConfig
    sc = Scenario("c", "reconnection", params={"cycles": 3, "down_s": 1.0, "settle_s": 2.0,
                                               "probe_interval_ms": 50, "probe_timeout_s": 1.0,
                                               "outage_min_probes": 2},
                  thresholds={"reconnect_time_max_ms": Threshold(max=2000)})
    res = run_scenario(sc, SimulatedBackend(aps, SimConfig(reassoc_ms=500)), aps)
    assert res.metrics["reconnect_count"] == 3
    assert 300 < res.metrics["reconnect_time_mean_ms"] < 1000
    assert res.passed


def test_impairment_always_cleaned_up(aps, sim_cfg):
    backend = SimulatedBackend(aps, sim_cfg)
    sc = Scenario("l", "packet_loss", params={"duration_s": 5.0, "loss_pct": 10.0, "delay_ms": 0.0,
                                              "jitter_ms": 0.0, "probe_interval_ms": 50,
                                              "probe_timeout_s": 1.0, "outage_min_probes": 2},
                  thresholds={"packet_loss_pct": Threshold(max=50)})
    res = run_scenario(sc, backend, aps)
    assert backend.impairment is None
    assert 3 < res.metrics["packet_loss_pct"] < 20


def test_backend_error_becomes_failed_result(aps, sim_cfg):
    class Broken(SimulatedBackend):
        def roam(self, bssid):  # not reached via action error handling; setup path
            raise RuntimeError  # pragma: no cover
    # A single AP makes availability+roam planning raise BackendError -> reported, not crashed
    sc = Scenario("a", "availability", params={"duration_s": 5.0, "roam_every_s": 2.0, "loss_pct": 0.0,
                                               "delay_ms": 0.0, "jitter_ms": 0.0, "probe_interval_ms": 100,
                                               "probe_timeout_s": 1.0, "outage_min_probes": 2})
    res = run_scenario(sc, SimulatedBackend(aps[:1], sim_cfg), aps[:1])
    assert not res.passed and "at least 2 APs" in res.error


def test_scenario_without_thresholds_does_not_pass_silently(aps, sim_cfg):
    sc = Scenario("n", "packet_loss", params={"duration_s": 2.0, "loss_pct": 0.0, "delay_ms": 0.0,
                                              "jitter_ms": 0.0, "probe_interval_ms": 50,
                                              "probe_timeout_s": 1.0, "outage_min_probes": 2})
    assert not run_scenario(sc, SimulatedBackend(aps, sim_cfg), aps).passed


def test_healthy_config_is_stable_across_seeds():
    """Thresholds must not flap on simulator randomness: pass for many seeds."""
    cfg = load_config(EXAMPLES / "default.yaml")
    for seed in range(25):
        for sc in cfg.scenarios:
            res = run_scenario(sc, SimulatedBackend(cfg.aps, cfg.simulation, seed=seed), cfg.aps)
            assert res.passed, (seed, sc.name, [c.message for c in res.checks if not c.passed])

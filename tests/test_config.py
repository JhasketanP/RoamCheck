import pytest

from roamcheck.config import ConfigError, load_config
from conftest import EXAMPLES


def test_examples_load():
    cfg = load_config(EXAMPLES / "default.yaml")
    assert len(cfg.aps) == 3 and len(cfg.scenarios) == 5
    assert cfg.scenarios[0].params["roams"] == 12
    assert cfg.scenarios[0].params["outage_min_probes"] == 2  # default merged in
    assert cfg.scenarios[0].thresholds["roam_latency_max_ms"].max == 200


def _write(tmp_path, text):
    p = tmp_path / "c.yaml"
    p.write_text(text)
    return p


BASE = """
network:
  aps:
    - {bssid: "02:00:00:aa:00:01"}
    - {bssid: "02:00:00:aa:00:02"}
scenarios:
"""


@pytest.mark.parametrize("scenario,msg", [
    ("  - {name: a, type: bogus}", "unknown type"),
    ("  - {name: a, type: roaming, params: {romas: 3}}", "unknown params"),
    ("  - {name: a, type: roaming, params: {roams: -1}}", "non-negative"),
    ("  - {name: a, type: roaming, thresholds: {nope_ms: {max: 1}}}", "unknown metric"),
    ("  - {name: a, type: roaming, thresholds: {packet_loss_pct: {avg: 1}}}", "'min' and/or 'max'"),
    ("  - {type: roaming}", "missing 'name'"),
])
def test_invalid_scenarios(tmp_path, scenario, msg):
    with pytest.raises(ConfigError, match=msg):
        load_config(_write(tmp_path, BASE + scenario))


def test_duplicate_names(tmp_path):
    text = BASE + "  - {name: a, type: packet_loss}\n  - {name: a, type: packet_loss}"
    with pytest.raises(ConfigError, match="unique"):
        load_config(_write(tmp_path, text))


def test_roaming_needs_two_aps(tmp_path):
    text = 'network: {aps: [{bssid: "02:00:00:aa:00:01"}]}\nscenarios:\n  - {name: a, type: roaming}'
    with pytest.raises(ConfigError, match="at least 2 APs"):
        load_config(_write(tmp_path, text))


def test_bad_bssid_and_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="Invalid BSSID"):
        load_config(_write(tmp_path, 'network: {aps: [{bssid: "nope"}]}\nscenarios:\n  - {name: a, type: packet_loss}'))
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "missing.yaml")

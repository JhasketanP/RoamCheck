"""YAML scenario configuration: schema, defaults and validation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .metrics import METRIC_NAMES

BSSID_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")

COMMON_PARAMS = {"probe_interval_ms": 50, "probe_timeout_s": 1.0, "outage_min_probes": 2}
PARAM_DEFAULTS: dict[str, dict] = {
    "roaming": {**COMMON_PARAMS, "probe_interval_ms": 20, "roams": 10, "dwell_s": 3.0},
    "packet_loss": {**COMMON_PARAMS, "duration_s": 30.0, "loss_pct": 0.0, "delay_ms": 0.0, "jitter_ms": 0.0},
    "reconnection": {**COMMON_PARAMS, "cycles": 5, "down_s": 1.0, "settle_s": 3.0},
    "availability": {
        **COMMON_PARAMS, "probe_interval_ms": 100, "duration_s": 120.0, "roam_every_s": 0.0,
        "loss_pct": 0.0, "delay_ms": 0.0, "jitter_ms": 0.0,
    },
}


class ConfigError(ValueError):
    """Raised for invalid configuration files."""


@dataclass(frozen=True)
class AccessPoint:
    bssid: str
    ssid: str = ""
    channel: int | None = None
    rssi: int = -55      # simulation only: signal seen by the client
    roam_ms: float = 60.0  # simulation only: mean roam time when roaming *to* this AP


@dataclass(frozen=True)
class Threshold:
    min: float | None = None
    max: float | None = None


@dataclass
class SimConfig:
    seed: int = 42
    base_rtt_ms: float = 5.0
    jitter_ms: float = 1.0
    reassoc_ms: float = 600.0
    roam_fail_pct: float = 0.0
    roam_fail_ms: float = 2500.0


@dataclass
class Scenario:
    name: str
    type: str
    description: str = ""
    params: dict = field(default_factory=dict)
    thresholds: dict[str, Threshold] = field(default_factory=dict)


@dataclass
class Config:
    interface: str = "wlan0"
    target: str = "192.168.1.1"
    aps: list[AccessPoint] = field(default_factory=list)
    simulation: SimConfig = field(default_factory=SimConfig)
    scenarios: list[Scenario] = field(default_factory=list)


def _norm_bssid(raw) -> str:
    bssid = str(raw).strip().lower()
    if not BSSID_RE.match(bssid):
        raise ConfigError(f"Invalid BSSID {raw!r} (expected aa:bb:cc:dd:ee:ff)")
    return bssid


def _parse_ap(raw: dict) -> AccessPoint:
    if not isinstance(raw, dict) or "bssid" not in raw:
        raise ConfigError(f"Each AP needs a 'bssid': {raw!r}")
    unknown = set(raw) - {"bssid", "ssid", "channel", "rssi", "roam_ms"}
    if unknown:
        raise ConfigError(f"Unknown AP keys {sorted(unknown)}")
    return AccessPoint(**{**raw, "bssid": _norm_bssid(raw["bssid"])})


def _parse_thresholds(name: str, raw: dict | None) -> dict[str, Threshold]:
    out = {}
    for metric, spec in (raw or {}).items():
        if metric not in METRIC_NAMES:
            raise ConfigError(f"[{name}] unknown metric {metric!r}. Known: {sorted(METRIC_NAMES)}")
        if not isinstance(spec, dict) or not spec or set(spec) - {"min", "max"}:
            raise ConfigError(f"[{name}] threshold for {metric!r} must use 'min' and/or 'max'")
        out[metric] = Threshold(**{k: float(v) for k, v in spec.items()})
    return out


def _parse_scenario(raw: dict, n_aps: int) -> Scenario:
    for key in ("name", "type"):
        if key not in raw:
            raise ConfigError(f"Scenario missing '{key}': {raw!r}")
    name, stype = str(raw["name"]), raw["type"]
    if stype not in PARAM_DEFAULTS:
        raise ConfigError(f"[{name}] unknown type {stype!r}. Choose from {sorted(PARAM_DEFAULTS)}")

    defaults = PARAM_DEFAULTS[stype]
    given = raw.get("params") or {}
    unknown = set(given) - set(defaults)
    if unknown:
        raise ConfigError(f"[{name}] unknown params {sorted(unknown)}. Valid: {sorted(defaults)}")
    params = {**defaults, **given}
    for key, value in params.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
            raise ConfigError(f"[{name}] param {key!r} must be a non-negative number, got {value!r}")
    for key in ("probe_interval_ms", "probe_timeout_s"):
        if params[key] <= 0:
            raise ConfigError(f"[{name}] param {key!r} must be > 0")
    if stype == "roaming" and n_aps < 2:
        raise ConfigError(f"[{name}] roaming scenarios need at least 2 APs under network.aps")
    if stype == "roaming" and params["roams"] < 1:
        raise ConfigError(f"[{name}] 'roams' must be >= 1")

    return Scenario(name, stype, str(raw.get("description", "")), params,
                    _parse_thresholds(name, raw.get("thresholds")))


def load_config(path: str | Path) -> Config:
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError("Top level of the config must be a mapping")

    net = data.get("network") or {}
    aps = [_parse_ap(a) for a in net.get("aps", [])]
    try:
        sim = SimConfig(**(data.get("simulation") or {}))
    except TypeError as exc:
        raise ConfigError(f"Invalid 'simulation' section: {exc}") from exc

    scenarios = [_parse_scenario(s, len(aps)) for s in data.get("scenarios", [])]
    if not scenarios:
        raise ConfigError("Config defines no scenarios")
    names = [s.name for s in scenarios]
    if len(set(names)) != len(names):
        raise ConfigError("Scenario names must be unique")

    return Config(
        interface=str(net.get("interface", "wlan0")),
        target=str(net.get("target", "192.168.1.1")),
        aps=aps, simulation=sim, scenarios=scenarios,
    )

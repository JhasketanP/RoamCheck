from pathlib import Path

import pandas as pd
import pytest

from roamcheck.config import AccessPoint, SimConfig

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

APS = [
    AccessPoint("02:00:00:aa:00:01", "Lab", 36, -50, 50.0),
    AccessPoint("02:00:00:aa:00:02", "Lab", 149, -55, 60.0),
]


@pytest.fixture
def aps():
    return list(APS)


@pytest.fixture
def sim_cfg():
    return SimConfig(seed=1)


def make_samples(pattern: str, interval: float = 0.1, bssid: str = "x") -> pd.DataFrame:
    """'.' = success, 'x' = lost probe."""
    return pd.DataFrame({
        "t": [i * interval for i in range(len(pattern))],
        "ok": [c == "." for c in pattern],
        "rtt_ms": [10.0 if c == "." else float("nan") for c in pattern],
        "bssid": [bssid if c == "." else "" for c in pattern],
        "rssi": [-50.0] * len(pattern),
    })

"""Metric extraction from probe samples and test events.

Samples: DataFrame with columns ``t`` (s since start), ``ok`` (bool), ``rtt_ms``,
``bssid`` (str, '' if unknown) and ``rssi``.
Events: list of dicts with at least ``t`` and ``kind`` (roam / disconnect / reconnect).

Measurement resolution for event latencies is one probe interval.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

NAN = float("nan")

BASE_METRICS = {
    "packet_loss_pct", "rtt_mean_ms", "rtt_p95_ms", "jitter_ms",
    "availability_pct", "outage_count", "longest_outage_ms",
}
ROAM_METRICS = {
    "roam_count", "roam_success_pct", "roam_latency_mean_ms",
    "roam_latency_p95_ms", "roam_latency_max_ms",
}
RECONNECT_METRICS = {
    "reconnect_count", "reconnect_success_pct", "reconnect_time_mean_ms",
    "reconnect_time_p95_ms", "reconnect_time_max_ms",
}
METRIC_NAMES = BASE_METRICS | ROAM_METRICS | RECONNECT_METRICS


@dataclass(frozen=True)
class Outage:
    start_s: float
    end_s: float
    probes: int

    @property
    def duration_ms(self) -> float:
        return (self.end_s - self.start_s) * 1000


def _interval(t: np.ndarray) -> float:
    d = np.diff(t)
    return float(np.median(d)) if len(d) else 0.0


def find_outages(samples: pd.DataFrame, min_consecutive: int = 2) -> list[Outage]:
    """Runs of >= ``min_consecutive`` lost probes (isolated losses are not outages)."""
    t = samples["t"].to_numpy(float)
    ok = samples["ok"].to_numpy(bool)
    n, interval, out, i = len(ok), _interval(t), [], 0
    while i < n:
        if ok[i]:
            i += 1
            continue
        j = i
        while j < n and not ok[j]:
            j += 1
        if j - i >= min_consecutive:
            out.append(Outage(float(t[i]), float(t[j]) if j < n else float(t[-1] + interval), j - i))
        i = j
    return out


def base_metrics(samples: pd.DataFrame, outage_min_probes: int = 2) -> dict[str, float]:
    if samples.empty:
        raise ValueError("No probe samples were collected")
    t = samples["t"].to_numpy(float)
    ok = samples["ok"].to_numpy(bool)
    rtts = samples.loc[samples["ok"], "rtt_ms"].to_numpy(float)
    interval = _interval(t)
    span = float(t[-1] + interval - t[0])
    outages = find_outages(samples, outage_min_probes)
    down = sum(o.end_s - o.start_s for o in outages)

    return {k: float(v) for k, v in {
        "packet_loss_pct": 100.0 * (1.0 - ok.mean()),
        "rtt_mean_ms": float(rtts.mean()) if len(rtts) else NAN,
        "rtt_p95_ms": float(np.percentile(rtts, 95)) if len(rtts) else NAN,
        "jitter_ms": float(np.abs(np.diff(rtts)).mean()) if len(rtts) > 1 else NAN,
        "availability_pct": 100.0 * (1.0 - min(down, span) / span) if span > 0 else 100.0 * ok.mean(),
        "outage_count": float(len(outages)),
        "longest_outage_ms": max((o.duration_ms for o in outages), default=0.0),
    }.items()}


def event_outcomes(samples: pd.DataFrame, events: list[dict], kind: str) -> list[dict]:
    """Per-event recovery latency: trigger -> first successful probe (on the target AP for roams)."""
    evs = sorted(events, key=lambda e: e["t"])
    out = []
    for idx, ev in enumerate(evs):
        if ev["kind"] != kind:
            continue
        outcome = {**ev, "latency_ms": None, "success": False}
        if not ev.get("error"):
            end = evs[idx + 1]["t"] if idx + 1 < len(evs) else math.inf
            mask = (samples["t"] >= ev["t"] - 1e-9) & (samples["t"] < end - 1e-9) & samples["ok"]
            if kind == "roam":
                mask &= samples["bssid"] == ev.get("target", "")
            hit = samples[mask]
            if len(hit):
                outcome["latency_ms"] = float((hit["t"].iloc[0] - ev["t"]) * 1000)
                outcome["success"] = True
        out.append(outcome)
    return out


def _latency_stats(prefix: str, label: str, outcomes: list[dict]) -> dict[str, float]:
    lat = [o["latency_ms"] for o in outcomes if o["success"]]
    return {
        f"{prefix}_count": float(len(outcomes)),
        f"{prefix}_success_pct": 100.0 * len(lat) / len(outcomes) if outcomes else NAN,
        f"{prefix}_{label}_mean_ms": float(np.mean(lat)) if lat else NAN,
        f"{prefix}_{label}_p95_ms": float(np.percentile(lat, 95)) if lat else NAN,
        f"{prefix}_{label}_max_ms": float(np.max(lat)) if lat else NAN,
    }


def compute_metrics(samples, events, params: dict) -> tuple[dict[str, float], dict[str, list[dict]]]:
    """All metrics for a run, plus per-event outcomes keyed by event kind."""
    metrics = base_metrics(samples, int(params.get("outage_min_probes", 2)))
    outcomes: dict[str, list[dict]] = {}
    if any(e["kind"] == "roam" for e in events):
        outcomes["roam"] = event_outcomes(samples, events, "roam")
        metrics.update(_latency_stats("roam", "latency", outcomes["roam"]))
    if any(e["kind"] == "reconnect" for e in events):
        outcomes["reconnect"] = event_outcomes(samples, events, "reconnect")
        metrics.update(_latency_stats("reconnect", "time", outcomes["reconnect"]))
    return metrics, outcomes

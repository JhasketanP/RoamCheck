"""Fixed-cadence probe loop that fires timed actions (roam, disconnect, ...) and records samples."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import pandas as pd

from .backends.base import Backend, BackendError


@dataclass
class Action:
    at_s: float
    kind: str
    fn: Callable[[dict], None]  # may annotate the event dict (e.g. target BSSID)


class Prober:
    def __init__(self, backend: Backend, interval_s: float, timeout_s: float = 1.0):
        self.backend, self.interval, self.timeout = backend, interval_s, timeout_s

    def run(self, duration_s: float, actions: list[Action] | None = None) -> tuple[pd.DataFrame, list[dict]]:
        b = self.backend
        pending = sorted(actions or [], key=lambda a: a.at_s)
        rows: list[dict] = []
        events: list[dict] = []
        start, k = b.now(), 0

        while k * self.interval < duration_s:
            wait = start + k * self.interval - b.now()
            if wait > 0:
                b.sleep(wait)
            elapsed = b.now() - start

            while pending and pending[0].at_s <= elapsed + 1e-9:
                action = pending.pop(0)
                event = {"t": elapsed, "kind": action.kind}
                try:
                    action.fn(event)
                except BackendError as exc:
                    event["error"] = str(exc)
                events.append(event)

            rtt = b.ping(self.timeout)
            info = b.connection_info()
            rows.append({
                "t": elapsed, "ok": rtt is not None, "rtt_ms": rtt if rtt is not None else float("nan"),
                "bssid": info.bssid or "", "rssi": float(info.rssi) if info.rssi is not None else float("nan"),
            })
            # Skip ticks we overran (slow real-hardware probes) instead of bursting to catch up.
            k = max(k + 1, math.ceil((b.now() - start) / self.interval - 1e-9))

        samples = pd.DataFrame(rows, columns=["t", "ok", "rtt_ms", "bssid", "rssi"])
        samples["ok"] = samples["ok"].astype(bool)
        return samples, events

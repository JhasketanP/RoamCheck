"""Deterministic 802.11 client simulator running in virtual time (no hardware, instant tests).

Models: per-AP signal strength, roam outages (lognormal around each AP's mean roam time),
failed roams that fall back to the old AP, deauth/reassociation delay, RSSI-dependent
loss and latency, and injected loss/delay/jitter (like ``tc netem``).
"""

from __future__ import annotations

import random

from ..config import AccessPoint, SimConfig
from .base import Backend, BackendError, ConnectionInfo


class SimulatedBackend(Backend):
    name = "simulated"

    def __init__(self, aps: list[AccessPoint], sim: SimConfig | None = None, seed: int | None = None):
        if not aps:
            raise BackendError("Simulation needs at least one AP under network.aps")
        self.aps = {ap.bssid: ap for ap in aps}
        self.sim = sim or SimConfig()
        self.rng = random.Random(self.sim.seed if seed is None else seed)
        self._now = 0.0
        self._current = aps[0].bssid
        self._pending: str | None = None
        self._outage_until = 0.0
        self._admin_down = False
        self.impairment: dict | None = None

    # ------------------------------------------------------------------ time
    def now(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += max(0.0, seconds)

    # ----------------------------------------------------------------- state
    def _settle(self) -> None:
        if self._pending and self._now >= self._outage_until:
            self._current, self._pending = self._pending, None

    def _is_down(self) -> bool:
        self._settle()
        return self._admin_down or self._now < self._outage_until

    def _rssi(self) -> int:
        return int(round(self.aps[self._current].rssi + self.rng.gauss(0, 1.5)))

    def connection_info(self) -> ConnectionInfo:
        if self._is_down():
            return ConnectionInfo(None)
        ap = self.aps[self._current]
        return ConnectionInfo(ap.bssid, self._rssi(), ap.ssid)

    # --------------------------------------------------------------- probing
    def ping(self, timeout_s: float = 1.0) -> float | None:
        if self._is_down():
            return None
        rssi = self._rssi()
        loss = 0.0
        if rssi < -75:  # weak signal -> retries and drops
            loss = min(0.6, (-75 - rssi) / 10 * 0.3)
        imp = self.impairment or {}
        keep = (1 - loss) * (1 - imp.get("loss_pct", 0.0) / 100)
        if self.rng.random() > keep:
            return None
        rtt = self.sim.base_rtt_ms + self.rng.expovariate(1 / max(self.sim.jitter_ms, 1e-6))
        if rssi < -70:
            rtt += (-70 - rssi) * 0.5
        rtt += imp.get("delay_ms", 0.0) + abs(self.rng.gauss(0, imp.get("jitter_ms", 0.0)))
        return round(rtt, 3) if rtt < timeout_s * 1000 else None

    # --------------------------------------------------------------- control
    def roam(self, bssid: str) -> None:
        if bssid not in self.aps:
            raise BackendError(f"Unknown BSSID {bssid}")
        if self._admin_down:
            raise BackendError("Not associated; cannot roam")
        self._settle()
        if bssid == self._current:
            return
        if self.rng.random() < self.sim.roam_fail_pct / 100:
            self._pending, duration = self._current, self.sim.roam_fail_ms / 1000  # falls back
        else:
            duration = self.aps[bssid].roam_ms * self.rng.lognormvariate(0, 0.25) / 1000
            self._pending = bssid
        self._outage_until = self._now + duration

    def disconnect(self) -> None:
        self._settle()
        self._admin_down, self._pending = True, None

    def reconnect(self) -> None:
        if not self._admin_down:
            return
        self._admin_down = False
        self._pending = self._current
        self._outage_until = self._now + self.sim.reassoc_ms * self.rng.lognormvariate(0, 0.3) / 1000

    def set_impairment(self, loss_pct: float = 0.0, delay_ms: float = 0.0, jitter_ms: float = 0.0) -> None:
        self.impairment = {"loss_pct": loss_pct, "delay_ms": delay_ms, "jitter_ms": jitter_ms}

    def clear_impairment(self) -> None:
        self.impairment = None

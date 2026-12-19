"""Scenario runners: roaming, packet_loss, reconnection, availability."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

import pandas as pd

from .backends.base import Backend, BackendError
from .config import AccessPoint, Scenario
from .metrics import compute_metrics
from .prober import Action, Prober
from .validation import Check, validate


@dataclass
class Plan:
    duration_s: float
    actions: list[Action] = field(default_factory=list)
    setup: Callable[[], None] = lambda: None
    teardown: Callable[[], None] = lambda: None


@dataclass
class ScenarioResult:
    scenario: Scenario
    samples: pd.DataFrame
    events: list[dict]
    outcomes: dict[str, list[dict]]
    metrics: dict[str, float]
    checks: list[Check]
    wall_time_s: float
    error: str | None = None

    @property
    def passed(self) -> bool:
        return self.error is None and bool(self.checks) and all(c.passed for c in self.checks)


def _ensure_on(backend: Backend, ap: AccessPoint) -> None:
    if backend.connection_info().bssid != ap.bssid:
        backend.roam(ap.bssid)
        backend.sleep(2.0)


def _roam_actions(backend: Backend, aps: list[AccessPoint], times: list[float]) -> list[Action]:
    """Each roam goes to the AP after the one the client is currently on (cycling)."""
    order = [ap.bssid for ap in aps]
    state = {"current": order[0]}

    def do_roam(event: dict) -> None:
        info = backend.connection_info()
        if info.bssid in order:
            state["current"] = info.bssid
        target = order[(order.index(state["current"]) + 1) % len(order)]
        event.update(target=target, source=state["current"])
        backend.roam(target)

    return [Action(t, "roam", do_roam) for t in times]


def _impairment_hooks(backend: Backend, p: dict):
    active = bool(p["loss_pct"] or p["delay_ms"] or p["jitter_ms"])
    setup = (lambda: backend.set_impairment(p["loss_pct"], p["delay_ms"], p["jitter_ms"])) if active else (lambda: None)
    return setup, backend.clear_impairment  # always clear, even if nothing was set


def _plan_roaming(sc, backend, aps) -> Plan:
    p = sc.params
    n, dwell = int(p["roams"]), float(p["dwell_s"])
    return Plan(
        duration_s=(n + 1) * dwell,
        actions=_roam_actions(backend, aps, [i * dwell for i in range(1, n + 1)]),
        setup=lambda: _ensure_on(backend, aps[0]),
    )


def _plan_packet_loss(sc, backend, aps) -> Plan:
    setup, teardown = _impairment_hooks(backend, sc.params)
    return Plan(float(sc.params["duration_s"]), setup=setup, teardown=teardown)


def _plan_reconnection(sc, backend, aps) -> Plan:
    p = sc.params
    cycles, down, settle = int(p["cycles"]), float(p["down_s"]), float(p["settle_s"])
    actions = []
    for c in range(cycles):
        t0 = c * (down + settle) + settle
        actions.append(Action(t0, "disconnect", lambda ev: backend.disconnect()))
        actions.append(Action(t0 + down, "reconnect", lambda ev: backend.reconnect()))
    return Plan(cycles * (down + settle) + settle, actions)


def _plan_availability(sc, backend, aps) -> Plan:
    p = sc.params
    duration, every = float(p["duration_s"]), float(p["roam_every_s"])
    setup_imp, teardown = _impairment_hooks(backend, p)
    actions, setup = [], setup_imp
    if every > 0:
        if len(aps) < 2:
            raise BackendError("availability with roam_every_s needs at least 2 APs")
        actions = _roam_actions(backend, aps, [k * every for k in range(1, int((duration - 1e-9) // every) + 1)])
        setup = lambda: (setup_imp(), _ensure_on(backend, aps[0]))  # noqa: E731
    return Plan(duration, actions, setup, teardown)


PLANNERS = {
    "roaming": _plan_roaming,
    "packet_loss": _plan_packet_loss,
    "reconnection": _plan_reconnection,
    "availability": _plan_availability,
}


def run_scenario(sc: Scenario, backend: Backend, aps: list[AccessPoint]) -> ScenarioResult:
    """Run one scenario; impairments are always cleaned up, backend errors become failed results."""
    wall = time.monotonic()
    plan = None
    try:
        plan = PLANNERS[sc.type](sc, backend, aps)
        plan.setup()
        prober = Prober(backend, sc.params["probe_interval_ms"] / 1000, sc.params["probe_timeout_s"])
        samples, events = prober.run(plan.duration_s, plan.actions)
        metrics, outcomes = compute_metrics(samples, events, sc.params)
        return ScenarioResult(sc, samples, events, outcomes, metrics,
                              validate(metrics, sc.thresholds), time.monotonic() - wall)
    except (BackendError, ValueError) as exc:
        empty = pd.DataFrame(columns=["t", "ok", "rtt_ms", "bssid", "rssi"])
        return ScenarioResult(sc, empty, [], {}, {}, [], time.monotonic() - wall, error=str(exc))
    finally:
        if plan is not None:
            try:
                plan.teardown()
            except BackendError:
                pass

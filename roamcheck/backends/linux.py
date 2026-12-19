"""Real-hardware backend for a Linux wireless client (needs root).

Uses standard tools: ``iw`` (link state/RSSI), ``wpa_cli`` (roam/disconnect/reconnect with
wpa_supplicant), ``tc netem`` (loss/delay/jitter injection) and ``ping`` (probes).
All commands go through an injectable runner so the logic is unit-testable without hardware.
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import Callable

from .base import Backend, BackendError, ConnectionInfo

REQUIRED_TOOLS = ("iw", "ping", "wpa_cli", "tc")
_RTT_RE = re.compile(r"time[=<]\s*([\d.]+)\s*ms")
_BSSID_RE = re.compile(r"Connected to ((?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})")
_SIGNAL_RE = re.compile(r"signal:\s*(-?\d+)\s*dBm")
_SSID_RE = re.compile(r"SSID:\s*(.+)")


@dataclass
class RunResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[list[str], float], RunResult]


def subprocess_runner(args: list[str], timeout: float) -> RunResult:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise BackendError(f"Command not found: {args[0]}") from exc
    except subprocess.TimeoutExpired:
        return RunResult(124, "", "timeout")
    return RunResult(p.returncode, p.stdout, p.stderr)


class LinuxBackend(Backend):
    name = "linux"

    def __init__(self, interface: str, target: str, runner: Runner | None = None, which=shutil.which):
        self.interface, self.target = interface, target
        self._real = runner is None
        self._runner = runner or subprocess_runner
        self._which = which

    # ------------------------------------------------------------- plumbing
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)

    def _run(self, args: list[str], timeout: float = 10.0) -> RunResult:
        return self._runner(args, timeout)

    def _ok(self, args: list[str], what: str) -> RunResult:
        res = self._run(args)
        if res.returncode != 0 or "FAIL" in res.stdout:
            raise BackendError(f"{what} failed: {(res.stderr or res.stdout).strip() or res.returncode}")
        return res

    def preflight(self) -> None:
        """Verify tools and privileges before running anything destructive."""
        missing = [t for t in REQUIRED_TOOLS if not self._which(t)]
        if missing:
            raise BackendError(f"Missing required tools: {', '.join(missing)} (install iw, iputils-ping, wpasupplicant, iproute2)")
        if self._real and hasattr(os, "geteuid") and os.geteuid() != 0:
            raise BackendError("The linux backend must run as root (tc/iw/wpa_cli need privileges)")

    # --------------------------------------------------------------- probing
    def ping(self, timeout_s: float = 1.0) -> float | None:
        wait = max(1, math.ceil(timeout_s))
        res = self._run(["ping", "-c", "1", "-W", str(wait), "-n", "-I", self.interface, self.target],
                        timeout=wait + 2)
        if res.returncode != 0:
            return None
        m = _RTT_RE.search(res.stdout)
        return float(m.group(1)) if m else None

    def connection_info(self) -> ConnectionInfo:
        res = self._run(["iw", "dev", self.interface, "link"])
        if res.returncode != 0 or "Not connected" in res.stdout:
            return ConnectionInfo(None)
        bssid = _BSSID_RE.search(res.stdout)
        signal = _SIGNAL_RE.search(res.stdout)
        ssid = _SSID_RE.search(res.stdout)
        return ConnectionInfo(
            bssid.group(1).lower() if bssid else None,
            int(signal.group(1)) if signal else None,
            ssid.group(1).strip() if ssid else None,
        )

    # --------------------------------------------------------------- control
    def roam(self, bssid: str) -> None:
        self._ok(["wpa_cli", "-i", self.interface, "roam", bssid], "wpa_cli roam")

    def disconnect(self) -> None:
        self._ok(["wpa_cli", "-i", self.interface, "disconnect"], "wpa_cli disconnect")

    def reconnect(self) -> None:
        self._ok(["wpa_cli", "-i", self.interface, "reconnect"], "wpa_cli reconnect")

    def set_impairment(self, loss_pct: float = 0.0, delay_ms: float = 0.0, jitter_ms: float = 0.0) -> None:
        """Egress-only netem on the client interface (affects packets the client sends)."""
        if not (loss_pct or delay_ms or jitter_ms):
            return self.clear_impairment()
        args = ["tc", "qdisc", "replace", "dev", self.interface, "root", "netem"]
        if loss_pct:
            args += ["loss", f"{loss_pct:g}%"]
        if delay_ms or jitter_ms:
            args += ["delay", f"{delay_ms:g}ms"] + ([f"{jitter_ms:g}ms"] if jitter_ms else [])
        self._ok(args, "tc netem")

    def clear_impairment(self) -> None:
        self._run(["tc", "qdisc", "del", "dev", self.interface, "root"])  # ok if none exists

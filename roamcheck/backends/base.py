"""Backend interface. A backend owns the clock so simulations can run in virtual time."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class BackendError(RuntimeError):
    """A device/OS operation failed (command error, missing tool, bad argument)."""


@dataclass(frozen=True)
class ConnectionInfo:
    bssid: str | None  # None when not associated
    rssi: int | None = None
    ssid: str | None = None


class Backend(ABC):
    name = "abstract"

    @abstractmethod
    def now(self) -> float: ...

    @abstractmethod
    def sleep(self, seconds: float) -> None: ...

    @abstractmethod
    def ping(self, timeout_s: float = 1.0) -> float | None:
        """One probe to the target; RTT in ms, or None if lost."""

    @abstractmethod
    def connection_info(self) -> ConnectionInfo: ...

    @abstractmethod
    def roam(self, bssid: str) -> None:
        """Ask the client to roam to ``bssid`` (returns when the request is issued)."""

    @abstractmethod
    def disconnect(self) -> None: ...

    @abstractmethod
    def reconnect(self) -> None: ...

    @abstractmethod
    def set_impairment(self, loss_pct: float = 0.0, delay_ms: float = 0.0, jitter_ms: float = 0.0) -> None: ...

    @abstractmethod
    def clear_impairment(self) -> None: ...

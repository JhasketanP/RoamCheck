import pytest

from roamcheck.backends import BackendError, LinuxBackend
from roamcheck.backends.linux import RunResult

IW_LINK = """Connected to AA:BB:CC:DD:EE:01 (on wlan0)
\tSSID: LabNet
\tfreq: 5180
\tsignal: -52 dBm
\ttx bitrate: 433.3 MBit/s
"""
PING_OK = "64 bytes from 192.168.1.1: icmp_seq=1 ttl=64 time=12.4 ms\n"


class FakeRunner:
    def __init__(self, responses=None):
        self.calls, self.responses = [], responses or {}

    def __call__(self, args, timeout):
        self.calls.append(args)
        for prefix, result in self.responses.items():
            if " ".join(args).startswith(prefix):
                return result
        return RunResult(0, "OK\n")


def backend(**responses):
    runner = FakeRunner(responses)
    return LinuxBackend("wlan0", "192.168.1.1", runner=runner), runner


def test_connection_info_parsing():
    b, _ = backend(**{"iw dev wlan0 link": RunResult(0, IW_LINK)})
    info = b.connection_info()
    assert (info.bssid, info.rssi, info.ssid) == ("aa:bb:cc:dd:ee:01", -52, "LabNet")


def test_not_connected():
    b, _ = backend(**{"iw dev": RunResult(0, "Not connected.\n")})
    assert b.connection_info().bssid is None


def test_ping_success_and_loss():
    b, runner = backend(ping=RunResult(0, PING_OK))
    assert b.ping(1.0) == 12.4
    assert runner.calls[0][:4] == ["ping", "-c", "1", "-W"] and "-I" in runner.calls[0]
    b, _ = backend(ping=RunResult(1, "", ""))
    assert b.ping() is None


def test_roam_command_and_failure():
    b, runner = backend()
    b.roam("aa:bb:cc:dd:ee:02")
    assert runner.calls[-1] == ["wpa_cli", "-i", "wlan0", "roam", "aa:bb:cc:dd:ee:02"]
    b, _ = backend(wpa_cli=RunResult(0, "FAIL\n"))
    with pytest.raises(BackendError, match="roam"):
        b.roam("aa:bb:cc:dd:ee:02")


def test_disconnect_reconnect_commands():
    b, runner = backend()
    b.disconnect()
    b.reconnect()
    assert [c[3] for c in runner.calls] == ["disconnect", "reconnect"]


def test_netem_commands():
    b, runner = backend()
    b.set_impairment(loss_pct=5, delay_ms=20, jitter_ms=4)
    assert runner.calls[-1] == ["tc", "qdisc", "replace", "dev", "wlan0", "root", "netem",
                                "loss", "5%", "delay", "20ms", "4ms"]
    b.set_impairment(loss_pct=1.5)
    assert runner.calls[-1][-2:] == ["loss", "1.5%"]
    b.set_impairment()  # all zero -> clear
    assert runner.calls[-1] == ["tc", "qdisc", "del", "dev", "wlan0", "root"]


def test_netem_failure_raises():
    b, _ = backend(tc=RunResult(2, "", "RTNETLINK answers: Operation not permitted"))
    with pytest.raises(BackendError, match="netem"):
        b.set_impairment(loss_pct=5)


def test_clear_impairment_tolerates_missing_qdisc():
    b, _ = backend(tc=RunResult(2, "", "Cannot delete qdisc"))
    b.clear_impairment()  # must not raise


def test_preflight_reports_missing_tools():
    b = LinuxBackend("wlan0", "1.1.1.1", runner=FakeRunner(), which=lambda t: None if t == "tc" else "/bin/" + t)
    with pytest.raises(BackendError, match="tc"):
        b.preflight()
    LinuxBackend("wlan0", "1.1.1.1", runner=FakeRunner(), which=lambda t: "/bin/" + t).preflight()

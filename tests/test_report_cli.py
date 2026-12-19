import json
import xml.etree.ElementTree as ET

from roamcheck.cli import main
from conftest import EXAMPLES


def test_cli_pass_writes_all_artifacts(tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["run", str(EXAMPLES / "default.yaml"), "--output", str(out)]) == 0
    for name in ("report.md", "results.json", "junit.xml", "roaming_latency_timeline.png",
                 "roaming_latency_roam.png", "roaming_latency_samples.csv"):
        assert (out / name).is_file(), name
    assert "Overall: ✅ PASS" in (out / "report.md").read_text()
    assert json.loads((out / "results.json").read_text())["passed"] is True
    suite = ET.parse(out / "junit.xml").getroot()
    assert suite.get("tests") == "5" and suite.get("failures") == "0"
    assert "5/5 scenarios passed" in capsys.readouterr().out


def test_cli_fail_exit_code_and_junit(tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["run", str(EXAMPLES / "degraded.yaml"), "--output", str(out)]) == 1
    assert "Overall: ❌ FAIL" in (out / "report.md").read_text()
    suite = ET.parse(out / "junit.xml").getroot()
    assert suite.get("failures") == "3"
    assert suite.find("testcase/failure") is not None
    assert "roam_latency_max_ms" in capsys.readouterr().out


def test_only_and_seed(tmp_path):
    out = tmp_path / "o"
    assert main(["run", str(EXAMPLES / "default.yaml"), "--only", "baseline_packet_loss",
                 "--seed", "7", "--output", str(out)]) == 0
    data = json.loads((out / "results.json").read_text())
    assert [s["name"] for s in data["scenarios"]] == ["baseline_packet_loss"]


def test_results_independent_of_selection(tmp_path):
    def loss(only):
        out = tmp_path / only[0]
        main(["run", str(EXAMPLES / "default.yaml"), "--only", *only, "--output", str(out)])
        d = json.loads((out / "results.json").read_text())
        return next(s for s in d["scenarios"] if s["name"] == "baseline_packet_loss")["metrics"]["rtt_mean_ms"]
    assert loss(["baseline_packet_loss"]) == loss(["roaming_latency", "baseline_packet_loss"])


def test_config_errors_exit_2(tmp_path, capsys):
    assert main(["run", "missing.yaml"]) == 2
    assert main(["run", str(EXAMPLES / "default.yaml"), "--only", "nope"]) == 2
    assert "error:" in capsys.readouterr().err


def test_list(capsys):
    assert main(["list", str(EXAMPLES / "default.yaml")]) == 0
    assert "reconnect_after_deauth" in capsys.readouterr().out


def test_linux_backend_preflight_failure_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("shutil.which", lambda tool: None)
    assert main(["run", str(EXAMPLES / "default.yaml"), "--backend", "linux", "--output", str(tmp_path)]) == 2
    assert "Missing required tools" in capsys.readouterr().err

# 📡 RoamCheck

[README.md](https://github.com/user-attachments/files/36596939/README.md)

**Automated wireless roaming & network reliability testing.**
RoamCheck drives a Wi-Fi client through controlled scenarios (AP roaming, packet loss, deauth/reconnect, long-run availability), measures what the user would actually experience, and **automatically passes or fails each run against thresholds**, so wireless regressions are caught by CI instead of by users.

![CI](https://github.com/YOUR_USERNAME/roamcheck/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

## Features

- **Four scenario types**, fully configurable in YAML
  | Type | What it measures |
  |---|---|
  | `roaming` | Handoff latency per roam, roam success rate, loss during roams |
  | `packet_loss` | Loss, RTT, p95 and jitter, optionally under injected loss/delay/jitter (`tc netem`) |
  | `reconnection` | Time to recover after deauth/disconnect, recovery success rate |
  | `availability` | Time-based availability %, outage count, longest outage (optionally with periodic roams) |
- **Automated pass/fail validation**: `min`/`max` thresholds on 20+ metrics, non-zero exit code for CI gating, JUnit XML output. A metric that could not be measured *fails*; it never passes silently.
- **Reports**: Markdown report with probe-timeline and per-event latency charts (Matplotlib), `results.json`, raw per-probe CSVs.
- **Two interchangeable backends**
  - `sim`: deterministic 802.11 simulator in virtual time. No hardware needed, the whole suite runs in seconds, ideal for CI and development.
  - `linux`: real hardware via `iw`, `wpa_cli`, `tc netem` and `ping`.
- **Safe by design**: impairments are always removed in a `finally` block, the Linux backend runs a preflight check (tools + root), and backend errors are reported as failed scenarios rather than crashes.
- **55 pytest tests**, including a multi-seed check that the healthy config never flaps, plus fake-runner tests that verify the exact shell commands issued to the OS.

## Quick start

```bash
git clone https://github.com/YOUR_USERNAME/roamcheck.git && cd roamcheck
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

roamcheck run examples/default.yaml      # healthy network -> all PASS, exit 0
roamcheck run examples/degraded.yaml     # degraded network -> FAIL, exit 1
roamcheck list examples/default.yaml
```

Output for `degraded.yaml` (one slow, weak AP, 20% roam failures, slow re-auth):

```
FAIL  roaming_latency (roaming)
      - roam_success_pct = 83.33 (required >= 100)
      - roam_latency_max_ms = 620.00 (required <= 200)
      - packet_loss_pct = 22.62 (required <= 5)
FAIL  reconnect_after_deauth (reconnection)
      - reconnect_time_max_ms = 2600.00 (required <= 1500)
FAIL  availability_with_roaming (availability)
      - availability_pct = 94.58 (required >= 99.5)
      - longest_outage_ms = 2500.00 (required <= 400)

0/3 scenarios passed. Report: results/report.md
```

Probe timeline: lost probes (red) cluster around failed roams and the weak AP:

![timeline](docs/degraded_timeline.png)

Per-roam latency vs. limit (failed roams marked):

![roam latency](docs/degraded_roam_latency.png)

## Defining scenarios

```yaml
network:
  interface: wlan0
  target: 192.168.1.1            # ping target (gateway)
  aps:
    - {bssid: "02:00:00:aa:00:01", ssid: LabNet, channel: 36,  rssi: -52, roam_ms: 45}
    - {bssid: "02:00:00:aa:00:02", ssid: LabNet, channel: 149, rssi: -55, roam_ms: 60}

scenarios:
  - name: roaming_latency
    type: roaming
    params: {roams: 12, dwell_s: 3, probe_interval_ms: 20}
    thresholds:
      roam_success_pct:    {min: 100}
      roam_latency_max_ms: {max: 200}
      packet_loss_pct:     {max: 5}
```

Unknown scenario types, parameters or metric names are rejected at load time, so typos can't silently disable a check. `rssi` and `roam_ms` are used by the simulator only.

**Common parameters:** `probe_interval_ms`, `probe_timeout_s`, `outage_min_probes` (consecutive lost probes that count as an outage, so isolated random loss is not an "outage").

**Metrics** usable in `thresholds`: `packet_loss_pct`, `rtt_mean_ms`, `rtt_p95_ms`, `jitter_ms`, `availability_pct`, `outage_count`, `longest_outage_ms`, `roam_count`, `roam_success_pct`, `roam_latency_{mean,p95,max}_ms`, `reconnect_count`, `reconnect_success_pct`, `reconnect_time_{mean,p95,max}_ms`.

## Running on real hardware (Linux)

Requirements: root, a wireless client managed by `wpa_supplicant`, two or more APs on the same SSID, and `iw`, `ping`, `wpa_cli`, `tc`.

```bash
sudo roamcheck run examples/default.yaml --backend linux --iface wlan0 --target 192.168.1.1
```

| Action | Command used |
|---|---|
| Link state / RSSI | `iw dev <if> link` |
| Roam | `wpa_cli -i <if> roam <bssid>` |
| Disconnect / reconnect | `wpa_cli -i <if> disconnect` / `reconnect` |
| Loss / delay / jitter | `tc qdisc replace dev <if> root netem ...` |
| Probe | `ping -c 1 -W <t> -I <if> <target>` |

Use a dedicated test interface/lab. Netem is applied on **egress only** and replaces the root qdisc on that interface.

## Architecture

```mermaid
flowchart LR
    Y[scenarios.yaml] --> C[config.py<br/>validation]
    C --> S[scenarios.py<br/>plan per scenario type]
    S --> P[prober.py<br/>fixed-cadence probes + timed actions]
    P <--> B{Backend}
    B --> SIM[simulated.py<br/>virtual-time 802.11 model]
    B --> LNX[linux.py<br/>iw / wpa_cli / tc / ping]
    P --> M[metrics.py<br/>outages, latencies, loss, jitter]
    M --> V[validation.py<br/>pass / fail]
    V --> R[reporting.py<br/>Markdown, JSON, CSV, JUnit, charts]
    R --> CLI[cli.py<br/>exit code for CI]
```

## CI integration

`.github/workflows/ci.yml` runs the tests, then `roamcheck run examples/default.yaml` as a regression gate and uploads the report as a build artifact. On a hardware lab runner, swap in `--backend linux` and publish `junit.xml` to your CI dashboard.

## Measurement notes & limitations

- Roam and reconnect latency resolution is one probe interval (default 20–50 ms). Latency = trigger → first successful probe (on the target BSSID for roams).
- On real hardware, a lost probe blocks up to `probe_timeout_s` (integer seconds for `ping -W`), which coarsens timing during outages.
- The simulator is a behavioural model for exercising the framework and tuning thresholds; real-world numbers must come from the `linux` backend.
- Roaming is requested via `wpa_cli roam`; actual behaviour depends on driver and AP support (802.11k/v/r).

## Project structure

```
roamcheck/
├── roamcheck/          # config, metrics, validation, prober, scenarios, reporting, cli
│   └── backends/       # base, simulated, linux
├── examples/           # default.yaml (passes), degraded.yaml (fails)
├── tests/              # 55 pytest tests
└── .github/workflows/  # CI
```

## License

MIT

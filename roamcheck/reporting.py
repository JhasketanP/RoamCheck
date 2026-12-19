"""Report generation: Markdown + charts, JSON, per-scenario CSV and JUnit XML for CI."""

from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from . import __version__  # noqa: E402
from .scenarios import ScenarioResult  # noqa: E402

KIND_COLORS = {"roam": "#f58518", "disconnect": "#e45756", "reconnect": "#54a24b"}
LATENCY_METRIC = {"roam": "roam_latency_max_ms", "reconnect": "reconnect_time_max_ms"}


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_")


def _clean(value):
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


def plot_timeline(result: ScenarioResult, path: Path) -> None:
    s = result.samples
    fig, ax = plt.subplots(figsize=(10, 3.6))
    ok, bad = s[s["ok"]], s[~s["ok"]]
    ax.plot(ok["t"], ok["rtt_ms"], ".", ms=3, color="#4c78a8", label="RTT")
    top = max(float(ok["rtt_ms"].max()) if len(ok) else 10.0, 10.0) * 1.15
    ax.plot(bad["t"], [-top * 0.05] * len(bad), "|", ms=10, color="#e45756", label="lost probe")
    seen = set()
    for ev in result.events:
        kind = ev["kind"]
        ax.axvline(ev["t"], color=KIND_COLORS.get(kind, "gray"), ls=":", lw=1,
                   label=kind if kind not in seen else None)
        seen.add(kind)
    ax.set_ylim(-top * 0.1, top)
    ax.set(xlabel="time (s)", ylabel="RTT (ms)", title=f"{result.scenario.name}: probe timeline")
    ax.legend(loc="upper right", fontsize=8, ncols=4)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def plot_event_latencies(result: ScenarioResult, kind: str, path: Path) -> None:
    outs = result.outcomes[kind]
    fig, ax = plt.subplots(figsize=(10, 3.2))
    xs = list(range(1, len(outs) + 1))
    good = [o["latency_ms"] or 0 for o in outs]
    ax.bar(xs, good, color=["#4c78a8" if o["success"] else "#e45756" for o in outs])
    for x, o in zip(xs, outs):
        if not o["success"]:
            ax.text(x, max(good + [1]) * 0.05, "FAILED", rotation=90, ha="center", va="bottom", color="#e45756")
    limit = result.scenario.thresholds.get(LATENCY_METRIC[kind])
    if limit and limit.max is not None:
        ax.axhline(limit.max, color="black", ls="--", lw=1, label=f"limit {limit.max:g} ms")
        ax.legend(fontsize=8)
    ax.set(xlabel=f"{kind} #", ylabel="latency (ms)", title=f"{result.scenario.name}: {kind} latency per event")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _metric_rows(result: ScenarioResult) -> str:
    rows = ["| Metric | Value |", "|---|---|"]
    rows += [f"| {k} | {'n/a' if math.isnan(v) else f'{v:.2f}'} |" for k, v in result.metrics.items()]
    return "\n".join(rows)


def _check_rows(result: ScenarioResult) -> str:
    if result.error:
        return f"**Scenario error:** {result.error}"
    if not result.checks:
        return "_No thresholds defined: nothing to validate._"
    rows = ["| Result | Check |", "|---|---|"]
    rows += [f"| {'✅ PASS' if c.passed else '❌ FAIL'} | {c.message} |" for c in result.checks]
    return "\n".join(rows)


def _event_rows(result: ScenarioResult, kind: str) -> str:
    rows = ["| # | t (s) | Detail | Latency (ms) | Outcome |", "|---|---|---|---|---|"]
    for i, o in enumerate(result.outcomes[kind], 1):
        detail = f"{o.get('source', '')} → {o.get('target', '')}".strip(" →") or o.get("error", "")
        lat = f"{o['latency_ms']:.1f}" if o["success"] else "-"
        rows.append(f"| {i} | {o['t']:.1f} | {detail} | {lat} | {'ok' if o['success'] else 'FAILED'} |")
    return "\n".join(rows)


def write_reports(results: list[ScenarioResult], outdir: str | Path, meta: dict) -> dict[str, Path]:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    overall = all(r.passed for r in results)

    md = [
        "# RoamCheck Report", "",
        f"**Overall: {'✅ PASS' if overall else '❌ FAIL'}**  ·  "
        f"{sum(r.passed for r in results)}/{len(results)} scenarios passed", "",
        f"- Generated: {generated}  ·  RoamCheck {__version__}",
        *[f"- {k}: {v}" for k, v in meta.items()], "",
        "## Summary", "", "| Scenario | Type | Result | Failed checks |", "|---|---|---|---|",
    ]
    for r in results:
        failed = [c.message for c in r.checks if not c.passed] or ([r.error] if r.error else [])
        md.append(f"| {r.scenario.name} | {r.scenario.type} | {'✅ PASS' if r.passed else '❌ FAIL'} | "
                  f"{'; '.join(failed) or '-'} |")

    for r in results:
        slug = _slug(r.scenario.name)
        md += ["", f"## {r.scenario.name}", "", f"_{r.scenario.description}_" if r.scenario.description else "",
               f"Type: `{r.scenario.type}` · params: `{r.scenario.params}`", "", "### Validation", "", _check_rows(r)]
        if not r.error:
            r.samples.to_csv(out / f"{slug}_samples.csv", index=False)
            plot_timeline(r, out / f"{slug}_timeline.png")
            md += ["", "### Metrics", "", _metric_rows(r), "", f"![timeline]({slug}_timeline.png)"]
            for kind in r.outcomes:
                plot_event_latencies(r, kind, out / f"{slug}_{kind}.png")
                md += ["", f"### {kind.capitalize()} events", "", _event_rows(r, kind),
                       "", f"![{kind} latency]({slug}_{kind}.png)"]

    paths = {"markdown": out / "report.md", "json": out / "results.json", "junit": out / "junit.xml"}
    paths["markdown"].write_text("\n".join(md) + "\n", encoding="utf-8")

    payload = {"generated": generated, "meta": meta, "passed": overall, "scenarios": [
        {"name": r.scenario.name, "type": r.scenario.type, "passed": r.passed, "error": r.error,
         "params": r.scenario.params, "metrics": r.metrics,
         "checks": [{"metric": c.metric, "op": c.op, "limit": c.limit, "value": c.value, "passed": c.passed}
                    for c in r.checks],
         "events": r.outcomes} for r in results]}
    paths["json"].write_text(json.dumps(_clean(payload), indent=2, default=lambda o: o.item() if hasattr(o, 'item') else str(o)), encoding="utf-8")

    suite = ET.Element("testsuite", name="roamcheck", tests=str(len(results)),
                       failures=str(sum(not r.passed for r in results)))
    for r in results:
        case = ET.SubElement(suite, "testcase", classname=r.scenario.type, name=r.scenario.name,
                             time=f"{r.wall_time_s:.3f}")
        if not r.passed:
            msgs = [c.message for c in r.checks if not c.passed] or [r.error or "no thresholds defined"]
            ET.SubElement(case, "failure", message="; ".join(msgs)).text = "\n".join(msgs)
    ET.ElementTree(suite).write(paths["junit"], encoding="utf-8", xml_declaration=True)
    return paths

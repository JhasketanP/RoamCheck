"""CLI: ``roamcheck run|list``. Exit codes: 0 all passed, 1 test failures, 2 config/backend error."""

from __future__ import annotations

import argparse
import sys
import zlib

from . import __version__
from .backends import BackendError, LinuxBackend, SimulatedBackend
from .config import ConfigError, load_config
from .reporting import write_reports
from .scenarios import run_scenario


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="roamcheck", description="Wireless roaming & network reliability testing")
    p.add_argument("--version", action="version", version=f"roamcheck {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run scenarios and validate results")
    run.add_argument("config", help="scenario YAML file")
    run.add_argument("--backend", choices=["sim", "linux"], default="sim")
    run.add_argument("--iface", help="wireless interface (linux backend)")
    run.add_argument("--target", help="ping target, e.g. the gateway (linux backend)")
    run.add_argument("--seed", type=int, help="simulation seed override")
    run.add_argument("--only", nargs="+", metavar="NAME", help="run only these scenarios")
    run.add_argument("--output", default="results", help="report directory (default: results)")

    ls = sub.add_parser("list", help="list scenarios in a config")
    ls.add_argument("config")
    return p


def _backend_factory(args, cfg):
    if args.backend == "linux":
        backend = LinuxBackend(args.iface or cfg.interface, args.target or cfg.target)
        backend.preflight()
        return lambda name: backend
    seed = cfg.simulation.seed if args.seed is None else args.seed
    # Per-scenario seed: results don't depend on which other scenarios ran.
    return lambda name: SimulatedBackend(cfg.aps, cfg.simulation, seed=seed ^ zlib.crc32(name.encode()))


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        cfg = load_config(args.config)
        if args.command == "list":
            for sc in cfg.scenarios:
                print(f"{sc.name:<28} {sc.type:<13} {sc.description}")
            return 0

        selected = cfg.scenarios
        if args.only:
            unknown = set(args.only) - {s.name for s in cfg.scenarios}
            if unknown:
                raise ConfigError(f"Unknown scenario(s): {', '.join(sorted(unknown))}")
            selected = [s for s in cfg.scenarios if s.name in args.only]

        factory = _backend_factory(args, cfg)
    except (ConfigError, BackendError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    results = []
    try:
        for sc in selected:
            res = run_scenario(sc, factory(sc.name), cfg.aps)
            results.append(res)
            print(f"{'PASS' if res.passed else 'FAIL'}  {sc.name} ({sc.type})")
            for c in res.checks:
                if not c.passed:
                    print(f"      - {c.message}")
            if res.error:
                print(f"      - error: {res.error}")
    except KeyboardInterrupt:
        print("\ninterrupted: cleaning up", file=sys.stderr)
        return 2

    meta = {"Backend": args.backend, "Config": args.config}
    if args.backend == "linux":
        meta.update(Interface=args.iface or cfg.interface, Target=args.target or cfg.target)
    else:
        meta["Simulation seed"] = cfg.simulation.seed if args.seed is None else args.seed
    paths = write_reports(results, args.output, meta)

    passed = sum(r.passed for r in results)
    print(f"\n{passed}/{len(results)} scenarios passed. Report: {paths['markdown']}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())

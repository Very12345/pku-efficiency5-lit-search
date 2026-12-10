#!/usr/bin/env python3
"""One entry point for the whole pipeline.

Two invocations replace five:

  run_all.py            P0 probe -> P1 harvest -> P1b incremental state -> P2 draft
                        the plan, then stop so you can edit plan.json
  run_all.py --finish   P3 rank -> P4 emit, using the plan you edited

Every phase still runs as its own script, so a failure is attributable and the
granular commands in SKILL.md remain available when something goes wrong.

Usage:
  run_all.py [--input /input] [--work /app/work] [--out /app/output/result.json]
  run_all.py --finish [--top 20]
Exit codes: 0 ok, 3 missing upstream artefact, 4 nothing readable, 5 contract check failed.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def run(script: str, args: list, label: str) -> int:
    cmd = [sys.executable, os.path.join(HERE, script)] + args
    print(f"\n=== {label}: {script} ===", file=sys.stderr)
    proc = subprocess.run(cmd)
    return proc.returncode


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Run the literature-search pipeline end to end.",
        epilog="Example: python3 scripts/run_all.py --finish --out /app/output/result.json",
    )
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output/result.json")
    ap.add_argument("--finish", action="store_true",
                    help="rank and emit using the plan.json you edited")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--check", action="store_true", default=True)
    args = ap.parse_args()

    paths = ["--work", args.work]
    if args.finish:
        code = run("constrain.py", paths, "P2a constrain to the corpus")
        if code not in (0,):
            sys.exit(code)
        code = run("rank.py", paths + ["--top", str(args.top), "--table"], "P3 rank")
        if code not in (0,):
            sys.exit(code)
        code = run("emit.py", paths + ["--out", args.out, "--check"], "P4 emit")
        if code not in (0,):
            sys.exit(code)
        print(f"\nresult: {args.out}", file=sys.stderr)
        return

    code = run("probe.py", ["--input", args.input] + paths, "P0 probe")
    if code not in (0, 3):
        sys.exit(code)
    code = run("extract.py", ["--input", args.input] + paths, "P1 harvest")
    if code not in (0,):
        sys.exit(code)
    code = run("stages.py", paths, "P1b incremental state")
    if code not in (0,):
        sys.exit(code)
    code = run("build_queries.py", paths, "P2 draft plan")
    if code not in (0,):
        sys.exit(code)

    plan = os.path.join(args.work, "plan.json")
    print(
        "\nNEXT: edit %s yourself - write the terms the literature actually uses,\n"
        "      fix the object/method/condition roles, then run:\n"
        "      python3 scripts/run_all.py --finish\n" % plan,
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()

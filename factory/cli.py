"""`factory` command line. Subcommands are added here as each stage is built."""

from __future__ import annotations

import argparse
import re
from collections.abc import Sequence
from pathlib import Path

from factory import __version__, doctor, mechanics

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / "IMPLEMENTATION_PLAN.md"
EVIDENCE = ROOT / "output" / "evidence"

_MILESTONE = re.compile(r"^\*\*(M\d+) (.+?)\*\*")
# A marker counts only directly after the item id: "- [ ] 3.8 needs-key: ...".
_ITEM = re.compile(r"^- \[( |x)\] \S+ (needs-key|blocked)?")


def milestone_table(plan_text: str) -> list[dict]:
    """Per milestone: counts of done, needs-key, blocked and open items."""
    rows: list[dict] = []
    for line in plan_text.splitlines():
        if m := _MILESTONE.match(line):
            rows.append(
                {"id": m[1], "title": m[2], "done": 0, "needs_key": 0, "blocked": 0, "open": 0}
            )
        elif (m := _ITEM.match(line)) and rows:
            if m[1] == "x":
                key = "done"
            else:
                key = {"needs-key": "needs_key", "blocked": "blocked", None: "open"}[m[2]]
            rows[-1][key] += 1
    return rows


def cmd_status(_args: argparse.Namespace) -> int:
    print(f"{'milestone':<34}{'done':>5}{'needs-key':>10}{'blocked':>8}{'open':>5}")
    for r in milestone_table(PLAN.read_text()):
        name = f"{r['id']} {r['title']}"
        print(f"{name:<34}{r['done']:>5}{r['needs_key']:>10}{r['blocked']:>8}{r['open']:>5}")
    files = [p for p in EVIDENCE.rglob("*.json")] if EVIDENCE.is_dir() else []
    if files:
        latest = max(files, key=lambda p: p.stat().st_mtime)
        print(f"latest evidence: {latest.relative_to(ROOT)}")
    else:
        print("latest evidence: none yet")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="factory", description="Click Task Factory")
    parser.add_argument("--version", action="version", version=f"factory {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="milestone table and latest evidence").set_defaults(
        func=cmd_status
    )
    sub.add_parser("doctor", help="check the host; writes reports/env.json").set_defaults(
        func=lambda _args: doctor.run(ROOT)
    )
    sub.add_parser(
        "mechanics", help="rerun the Harbor mechanics fixture; writes reports/harbor_mechanics.json"
    ).set_defaults(func=lambda _args: mechanics.run(ROOT))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)

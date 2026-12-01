"""`factory` command line. Subcommands are added here as each stage is built."""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from factory import __version__, doctor, environment, mechanics, probe

CONFIG = "factory.toml"
PLAN = "IMPLEMENTATION_PLAN.md"


class UsageError(Exception):
    """A problem the user fixes; printed as one line, exit 2, no traceback."""


def find_root(start: Path) -> Path:
    """The nearest directory at or above start that holds factory.toml.

    Found from the working directory, not from this file, so the command also works from a
    non-editable install whose code lives in site-packages.
    """
    for candidate in (start, *start.parents):
        if (candidate / CONFIG).is_file():
            return candidate
    raise UsageError(f"no {CONFIG} in {start} or any parent; run factory inside the project")


_MILESTONE = re.compile(r"^\*\*(M\d+) (.+?)\*\*")
# A marker counts only directly after the item id: "- [ ] 3.8 needs-key: ...".
_ITEM = re.compile(r"^- \[( |x|X)\] \S+ (needs-key|blocked)?")


def milestone_table(plan_text: str) -> list[dict]:
    """Per milestone: counts of done, needs-key, blocked and open items."""
    rows: list[dict] = []
    for line in plan_text.splitlines():
        if m := _MILESTONE.match(line):
            rows.append(
                {"id": m[1], "title": m[2], "done": 0, "needs_key": 0, "blocked": 0, "open": 0}
            )
        elif (m := _ITEM.match(line)) and rows:
            if m[1] in "xX":
                key = "done"
            else:
                key = {"needs-key": "needs_key", "blocked": "blocked", None: "open"}[m[2]]
            rows[-1][key] += 1
    return rows


def cmd_status(root: Path) -> int:
    plan = root / PLAN
    if not plan.is_file():
        raise UsageError(f"no {PLAN} in {root}")
    print(f"{'milestone':<34}{'done':>5}{'needs-key':>10}{'blocked':>8}{'open':>5}")
    for r in milestone_table(plan.read_text()):
        name = f"{r['id']} {r['title']}"
        print(f"{name:<34}{r['done']:>5}{r['needs_key']:>10}{r['blocked']:>8}{r['open']:>5}")
    evidence = root / "output" / "evidence"
    files = list(evidence.rglob("*.json")) if evidence.is_dir() else []
    if files:
        latest = max(files, key=lambda p: p.stat().st_mtime)
        print(f"latest evidence: {latest.relative_to(root)}")
    else:
        print("latest evidence: none yet")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="factory", description="Generates and validates Harbor feature-development tasks."
    )
    parser.add_argument("--version", action="version", version=f"factory {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="milestone table and latest evidence").set_defaults(
        func=cmd_status
    )
    sub.add_parser("doctor", help="check the host; writes reports/env.json").set_defaults(
        func=doctor.run
    )
    sub.add_parser(
        "mechanics", help="rerun the Harbor mechanics fixture; writes reports/harbor_mechanics.json"
    ).set_defaults(func=mechanics.run)
    image = sub.add_parser(
        "image", help="build the environment image at the base commit; writes reports/image.json"
    )
    image.add_argument("--no-cache", action="store_true", help="rebuild every layer")
    image.set_defaults(func=environment.run)
    sub.add_parser(
        "probe", help="run the repo's suite in the image; writes reports/probe.json"
    ).set_defaults(func=probe.run)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        options = {k: v for k, v in vars(args).items() if k not in ("command", "func")}
        return args.func(find_root(Path.cwd()), **options)
    except UsageError as exc:
        print(f"factory: error: {exc}", file=sys.stderr)
        return 2

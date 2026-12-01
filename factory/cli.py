"""`factory` command line. Subcommands are added here as each stage is built."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from factory import __version__, doctor, environment, mechanics, packager, probe
from factory.agents.runner import AgentError
from factory.gates import core as gates_core
from factory.stages import mine, novelty, propose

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


def cmd_package(root: Path, spec_dir: Path, out_dir: Path) -> int:
    if not (spec_dir / "spec.json").is_file():
        raise UsageError(f"{spec_dir} has no spec.json")
    try:
        task = packager.build_from_spec_dir(root, spec_dir, out_dir)
    except FileNotFoundError as exc:
        raise UsageError(str(exc)) from exc
    print(f"PACKAGE: {task}")
    return 0


def cmd_validate(root: Path, task_dir: Path, gates: str, evidence_dir: Path) -> int:
    wanted = [g.strip().upper() for g in gates.split(",") if g.strip()]
    unknown = sorted(set(wanted) - {"G1", "G2", "G3"})
    if unknown or not wanted:
        raise UsageError(f"unknown gates {unknown}; choose from G1,G2,G3")
    if not (task_dir / "task.toml").is_file():
        raise UsageError(f"{task_dir} is not a task package (no task.toml)")
    results, stale = gates_core.validate(root, task_dir, wanted, root / evidence_dir)
    for r in results:
        failed = [name for name, c in r["checks"].items() if not c["pass"]]
        print(f"{r['gate']}: {'PASS' if r['pass'] else 'FAIL ' + ', '.join(failed)}")
    if stale:
        print(f"STALE: evidence from a different package, rerun or delete: {', '.join(stale)}")
    ok = all(r["pass"] for r in results) and not stale
    print(f"VALIDATE: {'PASS' if ok else 'FAIL'} task={task_dir.name} gates={','.join(wanted)}")
    return 0 if ok else 1


def cmd_propose(root: Path) -> int:
    try:
        return propose.run(root)
    except (AgentError, FileNotFoundError) as exc:
        raise UsageError(str(exc)) from exc


def cmd_novelty(root: Path, seeds: bool) -> int:
    config = environment.load_config(root)
    if seeds:
        cards = novelty.seed_cards(config)
    else:
        cards_path = root / "reports" / "cards.json"
        if not cards_path.exists():
            raise UsageError(
                "reports/cards.json is missing; run `factory propose` (or use --seeds)"
            )
        cards = json.loads(cards_path.read_text())["cards"]
    results = novelty.run_cards(root, cards, root / "reports" / "novelty")
    for r in results:
        hits = {w: sorted(h) for w, h in r["hits"].items() if h}
        print(f"{r['card_id']}: {r['verdict']} new_names={r['new_names']} hits={hits}")
    kept = sum(not r["rejected"] for r in results)
    print(f"NOVELTY: {kept} kept, {len(results) - kept} rejected; wrote reports/novelty/")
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
    pack = sub.add_parser("package", help="build a Harbor task package from a spec directory")
    pack.add_argument("spec_dir", type=Path)
    pack.add_argument("out_dir", type=Path)
    pack.set_defaults(func=cmd_package)
    sub.add_parser("mine", help="symbol map and docs index; writes reports/mine.json").set_defaults(
        func=mine.run
    )
    sub.add_parser("propose", help="feature cards from the propose agent").set_defaults(
        func=cmd_propose
    )
    nov = sub.add_parser("novelty", help="novelty gate; writes reports/novelty/<card>.json")
    nov.add_argument("--seeds", action="store_true", help="judge the brief's seed features")
    nov.set_defaults(func=cmd_novelty)
    val = sub.add_parser("validate", help="run gates on a task package; writes gate evidence")
    val.add_argument("task_dir", type=Path)
    val.add_argument("--gates", default="G1,G2,G3", help="comma-separated, from G1,G2,G3")
    val.add_argument("--evidence-dir", type=Path, default=Path("output/evidence"))
    val.set_defaults(func=cmd_validate)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        options = {k: v for k, v in vars(args).items() if k not in ("command", "func")}
        return args.func(find_root(Path.cwd()), **options)
    except UsageError as exc:
        print(f"factory: error: {exc}", file=sys.stderr)
        return 2

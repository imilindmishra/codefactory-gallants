"""`factory mechanics`: regenerate the evidence behind the Harbor notes in AGENTS.md."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from factory import harbor

FIXTURE = Path("tests") / "fixtures" / "mechanics_task"


def _observed(trial: dict) -> dict:
    """The key=value lines the fixture's test.sh wrote into the verifier log dir."""
    if not trial["dir"]:
        return {}
    path = Path(trial["dir"]) / "verifier" / "mechanics.txt"
    if not path.exists():
        return {}
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def collect(root: Path) -> dict:
    fixture = root / FIXTURE
    version = subprocess.run(
        [harbor.harbor_exe(), "--version"], capture_output=True, text=True
    ).stdout.strip()
    report: dict = {"harbor_version": version, "fixture": str(FIXTURE)}
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        report["lint_default_rules"] = harbor.lint(fixture)
        report["lint_ignoring_shared_verifier"] = harbor.lint(fixture, ("shared-verifier",))

        top_level = tmp / "top_level" / "mechanics_task"
        shutil.copytree(fixture, top_level)
        toml = top_level / "task.toml"
        toml.write_text('base_commit = "' + "0" * 40 + '"\n' + toml.read_text())
        report["lint_top_level_base_commit"] = harbor.lint(top_level, ("shared-verifier",))

        for agent in ("nop", "oracle"):
            trial = harbor.run_trial(fixture, agent, tmp / f"jobs_{agent}")
            observed = _observed(trial)
            del trial["dir"]
            report[agent] = {**trial, "observed": observed}

        broken = tmp / "broken" / "mechanics_task"
        shutil.copytree(fixture, broken)
        (broken / "environment" / "Dockerfile").write_text("FROM ubuntu:24.04\nRUN false\n")
        trial = harbor.run_trial(broken, "nop", tmp / "jobs_broken")
        del trial["dir"]
        report["broken_environment"] = trial

    nop, oracle = report["nop"], report["oracle"]
    report["ok"] = (
        nop["reward"] == 0.0
        and oracle["reward"] == 1.0
        and nop["exception"] is None
        and oracle["exception"] is None
        and nop["observed"].get("net") == "down"
        and oracle["observed"].get("net") == "down"
    )
    return report


def run(root: Path) -> int:
    report = collect(root)
    (root / "reports").mkdir(exist_ok=True)
    out = root / "reports" / "harbor_mechanics.json"
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    for agent in ("nop", "oracle", "broken_environment"):
        r = report[agent]
        print(f"{agent}: reward={r['reward']} exception={r['exception']} exit={r['exit_code']}")
    print(f"MECHANICS: {'OK' if report['ok'] else 'FAIL'}; wrote {out.relative_to(root)}")
    return 0 if report["ok"] else 1

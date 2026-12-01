"""`factory probe`: run the repo's own suite in the image and keep the IDs that always pass.

Runs the suite N times in the shipped image (the repo's default order) and once in random
order in the validation image. A test that passes in every run is stable; one whose outcome
differs between runs is flaky and quarantined; failures or errors mean the base is not green.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from factory import environment

RUNS = 3


def junit_key(nodeid: str) -> tuple[str, str]:
    """The (classname, name) pair pytest's JUnit XML writes for a node ID.

    "tests/a/test_b.py::TestC::test_d[x::y]" -> ("tests.a.test_b.TestC", "test_d[x::y]")
    """
    head, bracket, params = nodeid.partition("[")
    path, *scopes = head.split("::")
    module = path.removesuffix(".py").replace("/", ".")
    return ".".join([module, *scopes[:-1]]), scopes[-1] + bracket + params


def outcomes(junit_xml: str, nodeids: list[str]) -> dict[str, str]:
    """Map every collected node ID to passed/failed/error/skipped, or missing if not reported."""
    by_key = {junit_key(n): n for n in nodeids}
    result = dict.fromkeys(nodeids, "missing")
    for case in ET.fromstring(junit_xml).iter("testcase"):
        nodeid = by_key.get((case.get("classname", ""), case.get("name", "")))
        if nodeid is None:
            raise ValueError(
                f"JUnit case not in collection: {case.get('classname')}::{case.get('name')}"
            )
        tags = {child.tag for child in case}
        if "error" in tags:
            result[nodeid] = "error"
        elif "failure" in tags:
            result[nodeid] = "failed"
        elif "skipped" in tags:
            result[nodeid] = "skipped"
        else:
            result[nodeid] = "passed"
    return result


def classify(runs: list[dict[str, str]]) -> dict[str, list[str]]:
    """Stable passes, consistent skips, flaky tests and consistent failures across runs."""
    groups: dict[str, list[str]] = {"stable": [], "skipped": [], "flaky": [], "failing": []}
    for nodeid in sorted(runs[0]):
        seen = {run[nodeid] for run in runs}
        if seen == {"passed"}:
            groups["stable"].append(nodeid)
        elif seen == {"skipped"}:
            groups["skipped"].append(nodeid)
        elif len(seen) > 1:
            groups["flaky"].append(nodeid)
        else:
            groups["failing"].append(nodeid)
    return groups


def _docker(image: str, workdir: str, out: Path, cmd: list[str]) -> subprocess.CompletedProcess:
    """Run cmd in a throwaway container with no network; /out is the host directory out."""
    owner = f"{os.getuid()}:{os.getgid()}"
    script = '"$@"; rc=$?; chown -R ' + owner + " /out; exit $rc"
    return subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "-w", workdir, "-v", f"{out}:/out"]
        + [image, "bash", "-c", script, "probe", *cmd],
        capture_output=True,
        text=True,
    )


def collect(image: str, workdir: str, test_cmd: tuple[str, ...], out: Path) -> list[str]:
    p = _docker(image, workdir, out, [*test_cmd, "--collect-only", "-q"])
    if p.returncode:
        raise RuntimeError(f"collection failed (exit {p.returncode}):\n{p.stdout[-2000:]}")
    return [line for line in p.stdout.splitlines() if "::" in line]


def run_suite(image: str, workdir: str, cmd: list[str], out: Path, nodeids: list[str]) -> dict:
    p = _docker(image, workdir, out, [*cmd, "--junitxml=/out/junit.xml", "-q"])
    junit = out / "junit.xml"
    if not junit.exists():
        raise RuntimeError(f"no JUnit XML (exit {p.returncode}):\n{p.stdout[-2000:]}")
    result = outcomes(junit.read_text(), nodeids)
    junit.unlink()
    return {
        "exit_code": p.returncode,
        "summary": p.stdout.strip().splitlines()[-1],
        "tests": result,
    }


def run(root: Path) -> int:
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    shipped, validation = environment.ensure_images(root)
    seed = int(config["repo"]["base_commit"][:8], 16)
    random_args = [a.format(seed=seed) for a in adapter.RANDOM_ORDER_ARGS]

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        nodeids = collect(shipped, workdir, adapter.TEST_CMD, out)
        plan = [(f"default-{i + 1}", shipped, list(adapter.TEST_CMD)) for i in range(RUNS)]
        plan.append(("random", validation, [*adapter.TEST_CMD, *random_args]))
        runs = {}
        for name, image, cmd in plan:
            runs[name] = run_suite(image, workdir, cmd, out, nodeids)
            print(f"{name:<10} exit={runs[name]['exit_code']} {runs[name]['summary']}")

    groups = classify([r["tests"] for r in runs.values()])
    report = {
        "base_commit": config["repo"]["base_commit"],
        "images": {"shipped": shipped, "validation": validation},
        "test_cmd": list(adapter.TEST_CMD),
        "random_order": {"args": random_args, "seed": seed},
        "collected": len(nodeids),
        "runs": {
            name: {"exit_code": r["exit_code"], "counts": _counts(r["tests"])}
            for name, r in runs.items()
        },
        "counts": {k: len(v) for k, v in groups.items()},
        "flaky": groups["flaky"],
        "failing": groups["failing"],
        "skipped": groups["skipped"],
    }
    report["ok"] = bool(nodeids) and not groups["failing"] and not groups["flaky"]
    reports = root / "reports"
    reports.mkdir(exist_ok=True)
    (reports / "probe.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    (reports / "stable_tests.json").write_text(json.dumps(groups["stable"], indent=1) + "\n")
    c = report["counts"]
    print(
        f"PROBE: {'OK' if report['ok'] else 'FAIL'} collected={len(nodeids)} stable={c['stable']}"
        f" skipped={c['skipped']} flaky={c['flaky']} failing={c['failing']};"
        " wrote reports/probe.json, reports/stable_tests.json"
    )
    return 0 if report["ok"] else 1


def _counts(tests: dict[str, str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for outcome in tests.values():
        counts[outcome] = counts.get(outcome, 0) + 1
    return dict(sorted(counts.items()))

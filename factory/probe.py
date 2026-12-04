"""`factory probe`: run the repo's own suite in the image and keep the IDs that always pass.

Runs the suite N times in the shipped image (the repo's default order) and once in random
order in the validation image. A test that passes in every run is stable; one whose outcome
differs between runs is flaky; failures or errors mean the base is not green.

Then every test file runs on its own. A task's verifier runs a subset of the suite, so a test
that passes with the whole suite but not alone (it relies on another file's imports or state)
is collection-dependent: quarantined with the reason and kept out of the stable list.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from factory import environment, packager, testrun
from factory.gates import determinism
from factory.reward import junit_key

RUNS = 3


def outcomes(junit_xml: str, nodeids: list[str]) -> dict[str, str]:
    """Map every collected node ID to passed/failed/error/skipped, or missing if not reported.

    A runner may report one ID more than once (vitest: the run and its type check); the first
    outcome that is not a pass is the ID's outcome."""
    by_key = {junit_key(n): n for n in nodeids}
    result = dict.fromkeys(nodeids, "missing")
    for case in ET.fromstring(junit_xml).iter("testcase"):
        nodeid = by_key.get((case.get("classname", ""), case.get("name", "")))
        if nodeid is None:
            raise ValueError(
                f"JUnit case not in collection: {case.get('classname')}::{case.get('name')}"
            )
        tags = {child.tag for child in case}
        if result[nodeid] not in ("missing", "passed"):
            continue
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


QUARANTINE_ALONE = (
    "passes with the whole suite, not when its file runs alone (collection-dependent)"
)


def quarantine(stable: list[str], alone: dict[str, str]) -> tuple[list[str], dict[str, str]]:
    """Split stable IDs into those that also pass alone, and quarantined ones with a reason."""
    kept = [n for n in stable if alone.get(n) == "passed"]
    quarantined = {n: f"{QUARANTINE_ALONE}: alone it was {alone.get(n, 'missing')}" for n in stable}
    for n in kept:
        del quarantined[n]
    return kept, quarantined


QUARANTINE_ENV = "passes by default, not under G4 variant"
# Outcomes that make a variant run again (skips and xfails are the suite's own, not failures).
RERUN_ON = {"failed", "error", "missing"}


def quarantine_env(
    stable: list[str],
    variants: dict[str, dict[str, str]],
    reruns: dict[str, dict[str, str]] | None = None,
) -> tuple[list[str], dict[str, str], list[str]]:
    """Stable IDs that also pass under every G4 variant; the rest quarantined with the variant
    (environment or order) they failed under. A variant with failures is run a second time
    (reruns): only a test that fails the same way both times is environment-dependent; one whose
    outcome changes between the two runs is flaky (third value) and fails the probe instead of
    being quarantined quietly."""
    reruns = reruns or {}
    kept, quarantined, flaky = [], {}, []
    for nodeid in stable:
        bad, unsteady = [], False
        for name, tests in variants.items():
            first = tests.get(nodeid, "missing")
            if first == "passed":
                continue
            second = reruns.get(name, {}).get(nodeid, "not rerun")
            unsteady |= second != first
            bad.append(f"{name}: {first}, rerun {second}")
        if unsteady:
            flaky.append(nodeid)
        elif bad:
            quarantined[nodeid] = f"{QUARANTINE_ENV} ({'; '.join(bad)})"
        else:
            kept.append(nodeid)
    return kept, quarantined, flaky


def verdict(nodeids: list[str], groups: dict, quarantined: dict, cap: int) -> bool:
    """The base is usable: tests collected, none failing or flaky, quarantine within the cap."""
    return (
        bool(nodeids) and not groups["failing"] and not groups["flaky"] and len(quarantined) <= cap
    )


def _docker(
    image: str,
    workdir: str,
    out: Path,
    args: list[str],
    body: str = '"$@"',
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """Run a bash body with args in a throwaway container with no network; /out is out."""
    # Same user as the verifier's test run (packager.RUN_UID), so stable IDs are measured
    # under the conditions they are graded in. out must be writable by that user.
    out.chmod(0o777)
    return subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "-w", workdir, "-v", f"{out}:/out"]
        + ["--user", f"{packager.RUN_UID}:{packager.RUN_UID}", "-e", "HOME=/tmp"]
        + [arg for k, v in (env or {}).items() for arg in ("-e", f"{k}={v}")]
        + [image, "bash", "-c", body, "probe", *args],
        capture_output=True,
        text=True,
        errors="replace",
    )


def collect(image: str, workdir: str, adapter, out: Path) -> list[str]:
    p = _docker(image, workdir, out, testrun.collect_cmd(adapter, [adapter.TESTS_DIR]))
    if p.returncode:
        raise RuntimeError(f"collection failed (exit {p.returncode}):\n{p.stdout[-2000:]}")
    return sorted(set(testrun.parse_collected(adapter, p.stdout, workdir)))


def run_suite(
    image: str,
    workdir: str,
    cmd: list[str],
    out: Path,
    nodeids: list[str],
    env: dict[str, str] | None = None,
    adapter=None,
) -> dict:
    """cmd: the test command (plus ordering words); the suite is the adapter's TESTS_DIR."""
    args = testrun.run_args(adapter, "/out/junit.xml", [adapter.TESTS_DIR])
    p = _docker(image, workdir, out, [*cmd, *args], env=env)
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


def run_each_file(
    image: str, workdir: str, adapter, out: Path, nodeids: list[str]
) -> dict[str, str]:
    """Outcome of every test when its file is the only one collected (one container)."""
    files = sorted({n.split("::", 1)[0] for n in nodeids})
    words = testrun.run_args(adapter, "/out/alone_$n.xml", ['"$f"'])
    body = (
        'n=0; for f in "$@"; do n=$((n+1)); '
        + shlex.join(adapter.TEST_CMD)
        + " "
        + " ".join(words)
        + " > /dev/null; done"
    )
    _docker(image, workdir, out, files, body)
    result: dict[str, str] = {}
    for i, f in enumerate(files, 1):
        junit = out / f"alone_{i}.xml"
        if not junit.exists():
            raise RuntimeError(f"no JUnit XML for {f} run alone")
        result |= outcomes(junit.read_text(), [n for n in nodeids if n.startswith(f + "::")])
        junit.unlink()
    return result


def run(root: Path) -> int:
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    shipped, validation = environment.ensure_images(root)
    seed = int(config["repo"]["base_commit"][:8], 16)
    random_args = [a.format(seed=seed) for a in adapter.RANDOM_ORDER_ARGS]

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        nodeids = collect(shipped, workdir, adapter, out)
        plan = [(f"default-{i + 1}", shipped, list(adapter.TEST_CMD)) for i in range(RUNS)]
        plan.append(("random", validation, [*adapter.TEST_CMD, *random_args]))
        runs = {}
        for name, image, cmd in plan:
            runs[name] = run_suite(image, workdir, cmd, out, nodeids, adapter=adapter)
            print(f"{name:<10} exit={runs[name]['exit_code']} {runs[name]['summary']}")
        alone = run_each_file(shipped, workdir, adapter, out, nodeids)
        print(f"{'each-file':<10} {_counts(alone)}")
        # The G4 variants: each with its own order seed and COLUMNS/LANG/TZ/PYTHONHASHSEED.
        variants = {}
        for v in determinism.variants(adapter):
            order = [a.format(seed=v["seed"]) for a in adapter.RANDOM_ORDER_ARGS]
            variants[v["name"]] = run_suite(
                validation,
                workdir,
                [*adapter.TEST_CMD, *order],
                out,
                nodeids,
                env=v["env"],
                adapter=adapter,
            )
            print(
                f"{v['name']:<10} exit={variants[v['name']]['exit_code']} "
                f"{variants[v['name']]['summary']}"
            )
        # A variant with any non-pass runs again, so one bad run cannot quarantine a test.
        reruns = {}
        for v in determinism.variants(adapter):
            if any(o in RERUN_ON for o in variants[v["name"]]["tests"].values()):
                order = [a.format(seed=v["seed"]) for a in adapter.RANDOM_ORDER_ARGS]
                reruns[v["name"]] = run_suite(
                    validation,
                    workdir,
                    [*adapter.TEST_CMD, *order],
                    out,
                    nodeids,
                    env=v["env"],
                    adapter=adapter,
                )
                print(f"{v['name'] + '*':<10} rerun {reruns[v['name']]['summary']}")

    groups = classify([r["tests"] for r in runs.values()])
    groups["stable"], quarantined = quarantine(groups["stable"], alone)
    groups["stable"], env_quarantined, env_flaky = quarantine_env(
        groups["stable"],
        {name: r["tests"] for name, r in variants.items()},
        {name: r["tests"] for name, r in reruns.items()},
    )
    quarantined |= env_quarantined
    groups["flaky"] += env_flaky
    cap = config["probe"]["max_quarantined"]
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
        "each_file_alone": {"files": len({n.split("::", 1)[0] for n in nodeids})}
        | {"counts": _counts(alone)},
        "g4_variants": {
            v["name"]: {
                "env": v["env"],
                "seed": v["seed"],
                "counts": _counts(variants[v["name"]]["tests"]),
            }
            for v in determinism.variants(adapter)
        },
        "g4_variant_reruns": {name: _counts(r["tests"]) for name, r in reruns.items()},
        "counts": {k: len(v) for k, v in groups.items()} | {"quarantined": len(quarantined)},
        "quarantined": quarantined,
        "flaky": groups["flaky"],
        "failing": groups["failing"],
        "skipped": groups["skipped"],
    }
    report["max_quarantined"] = cap
    report["ok"] = verdict(nodeids, groups, quarantined, cap)
    reports = root / "reports"
    reports.mkdir(exist_ok=True)
    (reports / "probe.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    (reports / "stable_tests.json").write_text(json.dumps(groups["stable"], indent=1) + "\n")
    c = report["counts"]
    print(
        f"PROBE: {'OK' if report['ok'] else 'FAIL'} collected={len(nodeids)} stable={c['stable']}"
        f" skipped={c['skipped']} flaky={c['flaky']} failing={c['failing']}"
        f" quarantined={c['quarantined']};"
        " wrote reports/probe.json, reports/stable_tests.json"
    )
    return 0 if report["ok"] else 1


def _counts(tests: dict[str, str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for outcome in tests.values():
        counts[outcome] = counts.get(outcome, 0) + 1
    return dict(sorted(counts.items()))

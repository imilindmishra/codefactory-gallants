"""G7 mutation (PROMPT.md section 5): mutants on the lines the reference patch adds, run against
the task's feature tests; at least 90% killed after triage; raw and triaged scores and every
survivor's diff are reported.

All mutants run in one container from the package's own image: the reference patch applied,
the feature tests added, a baseline run that must pass, then each mutant's file swapped in and
the feature tests run as the verifier's unprivileged user. A mutant is killed when any feature
test does not pass, or when the run crashes or times out. Triage is deterministic: a mutant
inside a docstring, or one that leaves the AST unchanged, is equivalent (model-based triage of
semantic equivalence is plan item 7.5).
"""

from __future__ import annotations

import json
import shlex
import subprocess
import tempfile
from pathlib import Path

from factory import packager
from factory.gates import determinism, mutator
from factory.stages import wrong

THRESHOLD = 0.9
# The check is named after the constant, not its value (plan 8.15); evidence written before 8.15
# carries LEGACY_KILL_RATE_CHECK, which readers still accept.
KILL_RATE_CHECK = "triaged_kill_rate_meets_threshold"
LEGACY_KILL_RATE_CHECK = "triaged_kill_rate_at_least_90_percent"
PER_MUTANT_TIMEOUT = 120  # seconds; a mutant that hangs is killed


def feature_tests(task: Path) -> tuple[list[str], list[str]]:
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task / "tests" / "pass_to_pass.json").read_text())
    files = {
        str(p.relative_to(task / "tests" / "feature"))
        for p in (task / "tests" / "feature").rglob("*.py")
    }
    ids = f2p + [n for n in p2p if n.split("::", 1)[0] in files]
    return ids, sorted(files)


def run(
    task: Path, adapter, workdir: str, image: str, base: dict[str, str], extra: tuple = ()
) -> dict:
    """The AST mutants plus `extra` (recorded semantic mutants, 7.5b), run together."""
    from factory.gates import semantic

    patch = (task / "solution" / "solution.patch").read_text()
    ref = wrong.patched_files(base, patch)
    found = []
    for path, lines in sorted(mutator.added_lines(patch).items()):
        if path in ref:
            found += mutator.mutants(path, ref[path], lines)
    result = run_mutants(task, adapter, workdir, image, found + list(extra))
    semantic.settle(result["mutants"])
    return result


def run_mutants(task: Path, adapter, workdir: str, image: str, found: list[dict]) -> dict:
    """Each mutant ({id, path, source}: one whole file over the reference) run against the
    feature tests in one container; sets killed/killed_by and drops source."""
    ids, files = feature_tests(task)
    uid = packager.RUN_UID
    with tempfile.TemporaryDirectory() as tmp:
        mut, out = Path(tmp) / "mut", Path(tmp) / "out"
        out.mkdir()
        out.chmod(0o777)
        for m in found:
            target = mut / m["id"] / m["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(m["source"])
        mut.mkdir(exist_ok=True)
        pytest = (
            f"timeout {PER_MUTANT_TIMEOUT} setpriv --reuid={uid} --regid={uid}"
            f" --clear-groups -- env HOME=/tmp {shlex.join(adapter.TEST_CMD)}"
            f" -c /tests/config/{adapter.TEST_CONFIG} --rootdir {workdir}"
            f' --junitxml="/out/$1.xml" {shlex.join(files)} > /dev/null 2>&1'
        )
        script = (
            f"git apply --binary /solution/solution.patch && cp -R /tests/feature/. {workdir}/"
            f" || exit 3; run() {{ {pytest}; }}; run baseline;"
            ' for pair in "$@"; do id=${pair%%:*}; p=${pair#*:}; cp "$p" /tmp/orig;'
            ' cp "/mut/$id/$p" "$p"; run "$id"; cp /tmp/orig "$p"; done; chmod -R a+r /out'
        )
        pairs = [f"{m['id']}:{m['path']}" for m in found]
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "-w",
                workdir,
                "-v",
                f"{(task / 'tests').resolve()}:/tests:ro",
                "-v",
                f"{(task / 'solution').resolve()}:/solution:ro",
                "-v",
                f"{mut}:/mut:ro",
                "-v",
                f"{out}:/out",
                image,
                "bash",
                "-c",
                script,
                "mutate",
                *pairs,
            ],
            capture_output=True,
            text=True,
        )
        baseline = determinism._outcomes(
            (out / "baseline.xml").read_text() if (out / "baseline.xml").exists() else None, ids
        )
        for m in found:
            junit = out / f"{m['id']}.xml"
            if not junit.exists():
                # The run broke (timeout, import error): the mutant is killed, but it names no
                # test as a killer, so it proves nothing about any single test (M4 review 5).
                m["killed"], m["killed_by"], m["no_report"] = True, [], True
                del m["source"]
                continue
            outcomes = determinism._outcomes(junit.read_text(), ids)
            failing = sorted(n for n, o in outcomes.items() if o != "passed")
            m["killed"] = bool(failing)
            m["killed_by"] = failing  # all of them: the stub check below needs every killer
            del m["source"]
    return {"baseline": baseline, "mutants": found}


# Which mutants count as stubs of the feature is decided by the mutator (`stub`): a trivial
# value of the right type, or a statement deleted inside a function body.


def new_test_functions(task: Path) -> dict[str, set[str]]:
    """The test functions of each NEW requirement, from the package's lists."""
    from factory.gates.trace import requirement_of
    from factory.gates.wrong_impl import test_function
    from factory.stages import spec

    reqs = spec.parse_requirements((task / "instruction.md").read_text())
    new = {r["id"] for r in reqs if r["tag"] == "NEW"}
    ids, _ = feature_tests(task)
    out: dict[str, set[str]] = {}
    for nodeid in ids:
        if (rid := requirement_of(nodeid)) in new:
            out.setdefault(rid, set()).add(test_function(nodeid))
    return out


def weak_functions(mutants: list[dict], functions: dict[str, set[str]]) -> dict:
    """NEW test functions that no stub mutant fails: a stub of the feature passes them (e.g. a
    hasattr or isinstance check), so they cannot tell a stub from an implementation
    (M4 review 4)."""
    from factory.gates.wrong_impl import test_function

    stubs = [m for m in mutants if m.get("stub") and not m.get("equivalent")]
    if not stubs:
        return {"no_stub_mutants": True}
    killers = {test_function(n) for m in stubs for n in m.get("killed_by", [])}
    weak = {rid: sorted(fns - killers) for rid, fns in functions.items() if fns - killers}
    return weak


def judge(result: dict, functions: dict[str, set[str]] | None = None) -> dict:
    """functions: new_test_functions(task); None means not given, which fails that check."""

    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    mutants = result["mutants"]
    killed = [m for m in mutants if m["killed"]]
    survivors = [m for m in mutants if not m["killed"]]
    equivalent = [m for m in survivors if m["equivalent"]]
    counted = len(mutants) - len(equivalent)
    raw = len(killed) / len(mutants) if mutants else 0.0
    triaged = len(killed) / counted if counted else 0.0
    real_survivors = [
        {k: m[k] for k in ("id", "family", "line", "diff")}
        for m in survivors
        if not m["equivalent"]
    ]
    baseline_bad = {n: o for n, o in result["baseline"].items() if o != "passed"}
    checks = {
        "baseline_passes": check(bool(result["baseline"]) and not baseline_bad, baseline_bad),
        "mutants_generated": check(
            counted > 0, {"total": len(mutants), "equivalent": len(equivalent)}
        ),
        "every_new_test_function_fails_a_stub": check(
            functions is not None and not (weak := weak_functions(mutants, functions)),
            "functions not given" if functions is None else weak,
        ),
        KILL_RATE_CHECK: check(
            counted > 0 and triaged >= THRESHOLD,
            {
                "raw": round(raw, 4),
                "triaged": round(triaged, 4),
                "killed": len(killed),
                "total": len(mutants),
                "equivalent": len(equivalent),
                "survivors": real_survivors,
            },
        ),
    }
    return {
        "gate": "G7",
        "pass": all(c["pass"] for c in checks.values()),
        "checks": checks,
        "scores": {"raw": round(raw, 4), "triaged": round(triaged, 4)},
    }

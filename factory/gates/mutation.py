"""G7 mutation (PROMPT.md section 5): mutants on the lines the reference patch adds, run against
the task's feature tests; at least 90% killed after triage; raw and triaged scores and every
survivor's diff are reported.

All mutants run in one container from the package's own image: the reference patch applied,
the feature tests added, a baseline run that must pass, then each mutant's file swapped in and
the feature tests run as the verifier's unprivileged user. A mutant is killed when any feature
test does not pass, or when the run crashes or times out. Triage is deterministic: a mutant
inside a docstring, or one that leaves the AST unchanged, is equivalent (model-based triage of
semantic equivalence is plan item 7.5).

Python files go through mutator.py; TypeScript and JavaScript files through ts_mutator.cjs, run
with Node and the repository's own `typescript` in the package image (plan 9.3), with the same
operator families and no equivalence triage (no docstrings; textual no-ops are never emitted).
"""

from __future__ import annotations

import difflib
import json
import shlex
import tempfile
from pathlib import Path

from factory import environment, packager, testrun
from factory.gates import determinism, mutator
from factory.stages import wrong

THRESHOLD = 0.9
# The check is named after the constant, not its value (plan 8.15); evidence written before 8.15
# carries LEGACY_KILL_RATE_CHECK, which readers still accept.
KILL_RATE_CHECK = "triaged_kill_rate_meets_threshold"
LEGACY_KILL_RATE_CHECK = "triaged_kill_rate_at_least_90_percent"
PER_MUTANT_TIMEOUT = 120  # seconds; a mutant that hangs is killed
SCRIPT_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
TS_MUTATOR = Path(__file__).with_name("ts_mutator.cjs")


def feature_tests(task: Path) -> tuple[list[str], list[str]]:
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task / "tests" / "pass_to_pass.json").read_text())
    from factory.gates.trace import feature_files

    files = feature_files(task)
    ids = f2p + [n for n in p2p if n.split("::", 1)[0] in set(files)]
    return ids, files


def run(
    task: Path, adapter, workdir: str, image: str, base: dict[str, str], extra: tuple = ()
) -> dict:
    """The AST mutants plus `extra` (recorded semantic mutants, 7.5b), run together."""
    from factory.gates import semantic

    patch = (task / "solution" / "solution.patch").read_text()
    ref = wrong.patched_files(base, patch)
    found, scripts = [], []
    for path, lines in sorted(mutator.added_lines(patch, suffixes=None).items()):
        if path in ref and path.endswith(".py"):
            found += mutator.mutants(path, ref[path], lines)
        elif path in ref and path.endswith(SCRIPT_SUFFIXES):
            scripts.append({"path": path, "source": ref[path], "lines": sorted(lines)})
    # mutator.mutants numbers each file from m001: renumber across files, or a patch touching
    # two .py files gives two mutants the same id (found while porting G7, 9.3).
    for i, m in enumerate(found, 1):
        m["id"] = f"m{i:03d}"
    if scripts:
        found += script_mutants(image, workdir, scripts)
    result = run_mutants(task, adapter, workdir, image, found + list(extra))
    semantic.settle(result["mutants"])
    return result


def script_mutants(image: str, workdir: str, files: list[dict]) -> list[dict]:
    """ts_mutator.cjs over files ([{path, source, lines}]) in the package image; the mutants in
    mutator.py's shape (ids s001..., kept apart from the Python mutants' m001...)."""
    p = environment.docker_run(
        ["--rm", "-i", "--network", "none", "-w", workdir]
        + ["-v", f"{TS_MUTATOR}:/factory/ts_mutator.cjs:ro", image]
        + ["node", "/factory/ts_mutator.cjs"],
        timeout=determinism.RUN_TIMEOUT,
        input=json.dumps(files),
    )
    if p.returncode:
        raise RuntimeError(f"ts_mutator failed (exit {p.returncode}): {p.stderr[-2000:]}")
    sources = {f["path"]: f["source"] for f in files}
    found = json.loads(p.stdout)
    found.sort(key=lambda m: (m["path"], m["line"], m["col"], m["family"], m["mutated"]))
    for i, m in enumerate(found, 1):
        m["id"] = f"t{i:03d}"
        m["equivalent"] = None
        m["diff"] = "".join(
            difflib.unified_diff(
                sources[m["path"]].splitlines(keepends=True),
                m["source"].splitlines(keepends=True),
                f"a/{m['path']}",
                f"b/{m['path']}",
                n=1,
            )
        )
    return found


def run_mutants(task: Path, adapter, workdir: str, image: str, found: list[dict]) -> dict:
    """Each mutant ({id, path, source}: one whole file over the reference) run against the
    feature tests in one container; sets killed/killed_by and drops source."""
    ids, files = feature_tests(task)
    uid = packager.RUN_UID
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        mut, out = Path(tmp) / "mut", Path(tmp) / "out"
        out.mkdir()
        out.chmod(0o777)
        for m in found:
            target = mut / m["id"] / m["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(m["source"])
        mut.mkdir(exist_ok=True)
        run_args = testrun.run_args(
            adapter,
            '"/out/$1.xml"',
            [shlex.join(files)],
            f"/tests/config/{adapter.TEST_CONFIG}",
            workdir,
        )
        pytest = (
            f"timeout {PER_MUTANT_TIMEOUT} setpriv --reuid={uid} --regid={uid}"
            f" --clear-groups -- env HOME=/tmp {shlex.join(adapter.TEST_CMD)}"
            f" {' '.join(run_args)} > /dev/null 2>&1"
        )
        script = (
            f"git apply --binary /solution/solution.patch && cp -R /tests/feature/. {workdir}/"
            f" || exit 3; run() {{ {pytest}; }}; run baseline;"
            ' for pair in "$@"; do id=${pair%%:*}; p=${pair#*:}; cp "$p" /tmp/orig;'
            ' cp "/mut/$id/$p" "$p"; run "$id"; cp /tmp/orig "$p"; done; chmod -R a+r /out'
        )
        pairs = [f"{m['id']}:{m['path']}" for m in found]
        p = environment.docker_run(
            [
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
            timeout=(len(found) + 1) * PER_MUTANT_TIMEOUT + 300,
        )
        killed = p.returncode == determinism.KILLED
        report = out / "baseline.xml"
        baseline = determinism._outcomes(
            report.read_text() if report.exists() and not killed else None, ids
        )
        for m in found:
            junit = out / f"{m['id']}.xml"
            if killed or not junit.exists():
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

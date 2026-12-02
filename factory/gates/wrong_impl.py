"""G6 wrong implementations (PROMPT.md section 5): one plausible wrong patch per NEW
requirement, breaking only that requirement; each is caught by a test tagged with that R-id.

The wrong patches are evidence (<evidence>/wrong/<R>.patch, written by stages/wrong.py) and are
replayed here through the package's own test.sh in the package's own image, as an agent's patch
would be graded. Their SHA-256 go into G6's provenance, so editing one makes G6 stale.

"Plausible" means a partial implementation: the wrong patch passes every case of at least one
test function of its own requirement and fails at least one test of it. A no-op, a deleted
feature or a stub (`raise NotImplementedError`, `return []`) passes no whole function, even when
its constant matches one parametrised case, so it cannot count (M4 reviews 2 and 3).
"""

from __future__ import annotations

import json
from pathlib import Path

from factory.gates import determinism
from factory.gates.trace import requirement_of
from factory.stages import spec


def _new_requirements(task: Path) -> list[dict]:
    reqs = spec.parse_requirements((task / "instruction.md").read_text())
    return [r for r in reqs if r["tag"] == "NEW"]


def inputs(task: Path) -> list[str]:
    """The wrong patches G6 replays, relative to the task's evidence dir."""
    return [f"wrong/{r['id']}.patch" for r in _new_requirements(task)]


def run(task: Path, evidence: Path, image: str) -> dict[str, dict]:
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task / "tests" / "pass_to_pass.json").read_text())
    results = {}
    for req in _new_requirements(task):
        patch_file = evidence / "wrong" / f"{req['id']}.patch"
        if not patch_file.exists():
            results[req["id"]] = {"present": False}
            continue
        graded = determinism._run_test_sh(image, task, patch_file.read_text(), {})
        results[req["id"]] = {
            "present": True,
            "reward": graded["reward"],
            "tests": determinism._records(graded["junit"], f2p, p2p)["tests"],
        }
    return results


def test_function(nodeid: str) -> str:
    """The test function a node ID runs: the ID without its parametrisation."""
    return nodeid.split("[", 1)[0]


def _outcome(record) -> str:
    return record["outcome"] if isinstance(record, dict) else record


def judge(results: dict[str, dict]) -> dict:
    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    missing = sorted(r for r, res in results.items() if not res["present"])
    uncaught, collateral, stubs = {}, {}, {}
    for rid, res in results.items():
        if not res["present"]:
            continue
        own_records = {n: r for n, r in res["tests"].items() if requirement_of(n) == rid}
        own = {n: _outcome(r) for n, r in own_records.items()}
        others = {n: _outcome(r) for n, r in res["tests"].items() if requirement_of(n) != rid}
        # Whole test functions, not parametrised cases: a stub's constant return value can
        # match one case (e.g. `[]` for an empty input) without implementing anything.
        functions: dict[str, list[str]] = {}
        for nodeid, outcome in own.items():
            functions.setdefault(test_function(nodeid), []).append(outcome)
        if not any(all(o == "passed" for o in cases) for cases in functions.values()):
            stubs[rid] = {f: cases for f, cases in functions.items()}
        if not any(o != "passed" for o in own.values()):
            uncaught[rid] = {"its_tests": own, "reward": res["reward"]}
        broken = {n: o for n, o in others.items() if o != "passed"}
        if broken:
            collateral[rid] = dict(list(broken.items())[:10])
    checks = {
        "every_new_requirement_has_a_wrong_patch": check(
            bool(results) and not missing, {"missing": missing}
        ),
        "each_wrong_patch_is_caught_by_its_requirement": check(not uncaught, uncaught),
        "each_wrong_patch_breaks_only_its_requirement": check(not collateral, collateral),
        # A partial implementation: every case of at least one of its requirement's test
        # functions passes (not a stub or no-op), while another case fails (caught above).
        "each_wrong_patch_partly_implements_its_requirement": check(not stubs, stubs),
    }
    return {"gate": "G6", "pass": all(c["pass"] for c in checks.values()), "checks": checks}

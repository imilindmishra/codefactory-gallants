"""G6 wrong implementations (PROMPT.md section 5): one plausible wrong patch per NEW
requirement, breaking only that requirement; each is caught by a test tagged with that R-id.

The wrong patches are evidence (<evidence>/wrong/<R>.patch, written by stages/wrong.py) and are
replayed here through the package's own test.sh in the package's own image, as an agent's patch
would be graded. Their SHA-256 go into G6's provenance, so editing one makes G6 stale.

"Plausible" is checked against the no-patch (nop) run from G2: a wrong patch whose own
requirement's tests all fail exactly as they do with no patch at all (same outcome and failure
kind, e.g. the new symbol is still missing) implements nothing, so it cannot count.
"""

from __future__ import annotations

import json
from pathlib import Path

from factory.evidence import trials
from factory.gates import determinism
from factory.gates.trace import requirement_of
from factory.stages import spec


def _new_requirements(task: Path) -> list[dict]:
    reqs = spec.parse_requirements((task / "instruction.md").read_text())
    return [r for r in reqs if r["tag"] == "NEW"]


def inputs(task: Path) -> list[str]:
    """The wrong patches G6 replays, relative to the task's evidence dir."""
    return [f"wrong/{r['id']}.patch" for r in _new_requirements(task)]


def nop_records(evidence: Path) -> dict[str, dict] | None:
    """Each feature test's record with no patch, from this package's G2 evidence."""
    path = evidence / "G2_nop.json"
    return json.loads(path.read_text()).get("fail_to_pass") if path.exists() else None


def _label(record) -> str:
    if not isinstance(record, dict):
        return str(record)
    return record["outcome"] + (f":{trials.failure_label(record)}" if "kind" in record else "")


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


def _outcome(record) -> str:
    return record["outcome"] if isinstance(record, dict) else record


def judge(results: dict[str, dict], nop: dict[str, dict] | None) -> dict:
    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    missing = sorted(r for r, res in results.items() if not res["present"])
    uncaught, collateral, like_nop = {}, {}, {}
    for rid, res in results.items():
        if not res["present"]:
            continue
        own_records = {n: r for n, r in res["tests"].items() if requirement_of(n) == rid}
        own = {n: _outcome(r) for n, r in own_records.items()}
        others = {n: _outcome(r) for n, r in res["tests"].items() if requirement_of(n) != rid}
        if nop is None or all(
            _label(r) == _label(nop.get(n, {"outcome": "missing"})) for n, r in own_records.items()
        ):
            like_nop[rid] = {n: _label(r) for n, r in own_records.items()}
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
        # nop None: no G2 nop evidence to compare against, so plausibility is unproven.
        "each_wrong_patch_differs_from_no_patch": check(
            nop is not None and not like_nop,
            {"same_as_no_patch": like_nop, "nop_found": nop is not None},
        ),
    }
    return {"gate": "G6", "pass": all(c["pass"] for c in checks.values()), "checks": checks}

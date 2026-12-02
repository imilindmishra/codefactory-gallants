"""G6 wrong implementations (PROMPT.md section 5): one plausible wrong patch per NEW
requirement, breaking only that requirement; each is caught by a test tagged with that R-id.

The wrong patches are evidence (<evidence>/wrong/<R>.patch, written by stages/wrong.py) and are
replayed here through the package's own test.sh in the package's own image, as an agent's patch
would be graded.
"""

from __future__ import annotations

import json
from pathlib import Path

from factory.gates import determinism
from factory.gates.trace import requirement_of
from factory.stages import spec


def run(task: Path, evidence: Path, image: str) -> dict[str, dict]:
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task / "tests" / "pass_to_pass.json").read_text())
    reqs = spec.parse_requirements((task / "instruction.md").read_text())
    results = {}
    for req in (r for r in reqs if r["tag"] == "NEW"):
        patch_file = evidence / "wrong" / f"{req['id']}.patch"
        if not patch_file.exists():
            results[req["id"]] = {"present": False}
            continue
        graded = determinism._run_test_sh(image, task, patch_file.read_text(), {})
        results[req["id"]] = {
            "present": True,
            "reward": graded["reward"],
            "tests": determinism._outcomes(graded["junit"], f2p + p2p),
        }
    return results


def judge(results: dict[str, dict]) -> dict:
    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    missing = sorted(r for r, res in results.items() if not res["present"])
    uncaught, collateral = {}, {}
    for rid, res in results.items():
        if not res["present"]:
            continue
        own = {n: o for n, o in res["tests"].items() if requirement_of(n) == rid}
        others = {n: o for n, o in res["tests"].items() if requirement_of(n) != rid}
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
    }
    return {"gate": "G6", "pass": all(c["pass"] for c in checks.values()), "checks": checks}

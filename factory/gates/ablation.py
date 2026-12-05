"""G9 spec ablation (PROMPT.md 5, L6): with requirement R_k deleted from the instruction, agent
C's patch fails the R_k tests and passes the rest. It shows every tested requirement carries
information the tests need: a requirement the agent meets without being told is not one.

Each requirement with feature tests (a `test_r<k>_` id in fail_to_pass) is ablated in turn: its
lines are cut from instruction.md and agent C (role solver_c, as G8) gets one attempt from that
text alone. There is no retry: feedback would name the R_k tests and put the requirement back.
R_k holds when at least one R_k test fails and every other listed test passes. A patch that
cannot be built or graded is a failure, never a pass.
"""

from __future__ import annotations

import json
from pathlib import Path


def ablated(instruction: str, req: dict) -> str:
    """The instruction without requirement `req` (its whole line span)."""
    lines = instruction.splitlines(keepends=True)
    return "".join(lines[: req["start"]] + lines[req["end"] :])


def run(runner, adapter, task: Path, files: dict[str, str], grade, make_patch) -> dict:
    from factory.gates import independent, trace
    from factory.stages import spec

    instruction = (task / "instruction.md").read_text()
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    by_req: dict[str, list[str]] = {}
    for nodeid in f2p:
        if rid := trace.requirement_of(nodeid):
            by_req.setdefault(rid, []).append(nodeid)
    out = {}
    for req in spec.parse_requirements(instruction):
        tests = by_req.get(req["id"])
        if not tests:
            continue
        text = ablated(instruction, req)
        msgs = independent.messages(adapter, text, files)
        _, attempt, records = independent.one_attempt(
            runner, adapter, files, msgs, grade, make_patch
        )
        failed = sorted(n for n, r in records.items() if r["outcome"] != "passed")
        own = sorted(set(failed) & set(tests))
        out[req["id"]] = {
            "tests": sorted(tests),
            "reward": attempt.get("reward"),
            "error": attempt.get("error"),
            "own_tests_failed": own,
            "other_tests_failed": sorted(set(failed) - set(tests)),
            "graded": bool(records),
            "cache_key": attempt["cache_key"],
        }
    return {"requirements": out}


def judge(result: dict) -> dict:
    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    reqs = result["requirements"]
    ungraded = sorted(r for r, v in reqs.items() if not v["graded"])
    unneeded = sorted(r for r, v in reqs.items() if v["graded"] and not v["own_tests_failed"])
    collateral = {r: v["other_tests_failed"] for r, v in reqs.items() if v["other_tests_failed"]}
    checks = {
        "some_requirement_ablated": check(bool(reqs), sorted(reqs)),
        "every_ablation_graded": check(not ungraded, ungraded),
        "each_requirement_is_needed": check(not unneeded, unneeded),
        "nothing_else_breaks": check(not collateral, collateral),
    }
    needed = sum(1 for v in reqs.values() if v["graded"] and v["own_tests_failed"])
    return {
        "gate": "G9",
        "pass": all(c["pass"] for c in checks.values()),
        "checks": checks,
        "independence": {"needed": needed, "ablated": len(reqs)},
    }


def spec_repair(runner, instruction: str, result: dict) -> dict:
    from factory.gates import independent, trace

    reqs = result["requirements"]
    unneeded = [f"- {r}" for r, v in reqs.items() if v["graded"] and not v["own_tests_failed"]]
    collateral = [
        f"- {r}: tests of "
        + ", ".join(sorted({trace.requirement_of(t) or "existing tests" for t in other}))
        + " failed"
        for r, v in reqs.items()
        if (other := v["other_tests_failed"])
    ]
    prompt = (
        (independent.PROMPTS / "g9_spec_repair.md")
        .read_text()
        .format(
            instruction=instruction,
            unneeded="\n".join(unneeded) or "(none)",
            collateral="\n".join(collateral) or "(none)",
        )
    )
    return independent.rewrite(runner, instruction, prompt)


def write(task: Path, evidence: Path, result: dict, runner_kind: str) -> dict:
    from factory.evidence import provenance

    prov = provenance.provenance(task) | {"runner": runner_kind}
    gate = judge(result) | {"provenance": prov}
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "G9.json").write_text(json.dumps(gate, indent=1, sort_keys=True) + "\n")
    record = {"provenance": prov} | result
    (evidence / "G9_ablations.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return gate

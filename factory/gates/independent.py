"""G8 independent solver (PROMPT.md 5, L5): agent C scores 1.0 from instruction.md alone within
3 attempts. On failure the cause is classified as an ambiguous spec, an over-strict test or a
solver error (the first two are for repair, 7.1b).

Agent C (role `solver_c`, a different model from solver A where configured) sees only the
instruction and the base source of the modules the instruction names, as an agent exploring the
repository would; never the card, the reference solution or the tests. Its edits are applied to
the base files, turned into a patch in the environment image and graded by the package's own
test.sh, exactly as an agent's patch is. Between attempts it is told which tests failed and their
first failure line, not their source.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from factory import testrun

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
ATTEMPTS = 3
CLASSES = ("ambiguous_spec", "over_strict_test", "solver_error")


def modules_for(instruction: str, adapter, files: dict[str, str], limit: int = 4) -> list[str]:
    """Source files the instruction names: dotted `package.module...` paths and `module.py`."""
    found: list[str] = []
    for dotted in re.findall(rf"\b{re.escape(adapter.PACKAGE)}((?:\.\w+)+)", instruction):
        parts = dotted.strip(".").split(".")
        for i in range(len(parts), 0, -1):
            path = f"{adapter.SOURCE_DIR}/{'/'.join(parts[:i])}.py"
            if path in files:
                found.append(path)
                break
        else:
            # `pkg.Group` names a re-exported symbol, not a module: the module that defines it
            # (first live run: C saw only __init__.py and could not edit core.py).
            found += defining_modules(parts[0], adapter, files)
    for name in re.findall(r"\b([\w/]+\.py)\b", instruction):
        path = name if name in files else f"{adapter.SOURCE_DIR}/{name}"
        if path in files:
            found.append(path)
    unique = list(dict.fromkeys(found))
    return unique[:limit] or [f"{adapter.SOURCE_DIR}/__init__.py"]


def defining_modules(name: str, adapter, files: dict[str, str]) -> list[str]:
    """Source modules with a top-level `class name` or `def name`."""
    pattern = re.compile(rf"^(?:class|def|async def)\s+{re.escape(name)}\b", re.M)
    return sorted(
        p for p, text in files.items()
        if p.startswith(f"{adapter.SOURCE_DIR}/") and p.endswith(".py") and pattern.search(text)
    )  # fmt: skip


def messages(adapter, instruction: str, files: dict[str, str]) -> list[dict]:
    sources = "\n\n".join(
        f"### {p}\n```python\n{files[p]}\n```" for p in modules_for(instruction, adapter, files)
    )
    prompt = (
        (PROMPTS / "g8_solve.md")
        .read_text()
        .format(package=adapter.PACKAGE, instruction=instruction, sources=sources)
    )
    return [{"role": "user", "content": prompt}]


def _failing(records: dict[str, dict]) -> list[str]:
    return [
        f"{n}: {(r.get('message') or r['outcome']).splitlines()[0][:200]}"
        for n, r in sorted(records.items())
        if r["outcome"] != "passed"
    ][:20]


def classify(runner, task: Path, attempts: list[dict]) -> dict:
    """Why C failed, from the instruction, C's last patch and what failed (role `repair`)."""
    prompt = (
        (PROMPTS / "g8_classify.md")
        .read_text()
        .format(
            instruction=(task / "instruction.md").read_text(),
            patch=attempts[-1].get("patch", "")[:20_000],
            failing="\n".join(attempts[-1].get("failing", [])) or "(none recorded)",
            classes=", ".join(CLASSES),
        )
    )
    reply = runner.run("repair", [{"role": "user", "content": prompt}])
    try:
        data = json.loads(re.search(r"\{.*\}", reply.text, re.S)[0])
        label = data.get("class")
    except (TypeError, json.JSONDecodeError):
        data, label = {}, None
    if label not in CLASSES:
        return {"class": "unclassified", "reason": f"unparsable classification: {reply.text[:200]}"}
    return {"class": label, "reason": str(data.get("reason", ""))[:1000]}


def one_attempt(runner, adapter, files, msgs, grade, make_patch):
    """One reply from agent C, applied, made into a patch and graded: (reply, attempt record,
    per-test records). An edit that cannot be applied gives reward None and an `error`."""
    from factory.stages import solve

    protected = testrun.protected(adapter)
    reply = runner.run("solver_c", msgs)
    attempt: dict = {"cache_key": reply.cache_key}
    records: dict = {}
    try:
        changed = solve.apply_edits(
            files, solve.parse_edits(reply.text), adapter.TESTS_DIR, protected,
            (adapter.TEST_CONFIG,),
        )  # fmt: skip
        made = make_patch(changed)
        attempt["patch"] = made.get("patch", "")
        if not attempt["patch"]:
            raise solve.EditError(made.get("error") or "the edits changed nothing")
        reward, records = grade(attempt["patch"])
        attempt |= {"reward": reward, "failing": _failing(records)}
    except solve.EditError as exc:
        attempt |= {"reward": None, "error": str(exc)[:500]}
    return reply, attempt, records


def run(
    runner, adapter, task: Path, files: dict[str, str], image: str, workdir: str, grade, make_patch
) -> dict:
    """Up to ATTEMPTS tries by agent C. grade(patch) -> (reward, records); make_patch(changed)
    -> check_in_container-style dict. Returns every attempt and, on failure, the class."""
    instruction = (task / "instruction.md").read_text()
    msgs = messages(adapter, instruction, files)
    attempts: list[dict] = []
    for _ in range(ATTEMPTS):
        reply, attempt, records = one_attempt(runner, adapter, files, msgs, grade, make_patch)
        if "error" in attempt:
            feedback = f"your edits could not be applied: {attempt['error']}"
        else:
            feedback = "\n".join(attempt["failing"]) or f"reward {attempt['reward']}"
        attempts.append(attempt)
        if attempt.get("reward") == 1.0:
            return {"passed": True, "attempts": attempts}
        msgs = [
            *msgs,
            {"role": "assistant", "content": reply.text},
            {
                "role": "user",
                "content": f"Not accepted. What failed:\n{feedback}\nReply again with edit blocks.",
            },
        ]
    return {
        "passed": False,
        "attempts": attempts,
        "classification": classify(runner, task, attempts),
    }


def judge(result: dict) -> dict:
    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    rewards = [a.get("reward") for a in result["attempts"]]
    checks = {
        "independent_solver_scores_one": check(
            result["passed"], {"rewards": rewards, "classification": result.get("classification")}
        ),
        "within_three_attempts": check(len(rewards) <= ATTEMPTS, len(rewards)),
    }
    return {"gate": "G8", "pass": all(c["pass"] for c in checks.values()), "checks": checks}


# -- shared tools and the repairs (7.1b) ---------------------------------------------------
REPAIRABLE = ("ambiguous_spec", "over_strict_test")


def tools(task: Path, adapter, workdir: str, env_image: str):
    """grade(patch) through the package's own test.sh in its image, and make_patch(changed)
    in the environment image: the two things `run` needs."""
    from factory.gates import core, determinism
    from factory.stages import solve

    rc, tail, pkg_image = core.package_image(task)
    if rc:
        raise RuntimeError(f"image build failed:\n{tail}")
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task / "tests" / "pass_to_pass.json").read_text())

    def grade(patch):
        out = determinism._run_test_sh(pkg_image, task, patch, {})
        return out["reward"], determinism._records(out["junit"], f2p, p2p)["tests"]

    def make_patch(changed):
        return solve.check_in_container(env_image, workdir, adapter, changed, [])

    return grade, make_patch


def write(task: Path, evidence: Path, result: dict, runner_kind: str) -> dict:
    """G8.json (counted by certify) and G8_attempts.json, with provenance."""
    from factory.evidence import provenance

    prov = provenance.provenance(task) | {"runner": runner_kind}
    gate = judge(result) | {"provenance": prov}
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "G8.json").write_text(json.dumps(gate, indent=1, sort_keys=True) + "\n")
    record = {"provenance": prov} | result
    (evidence / "G8_attempts.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return gate


def spec_repair(runner, instruction: str, result: dict) -> dict:
    """An ambiguous spec, rewritten by the `repair` role to remove the ambiguity: the same
    requirement ids and tags, checked by the spec stage's own rules."""
    attempts = result["attempts"]
    prompt = (
        (PROMPTS / "g8_spec_repair.md")
        .read_text()
        .format(
            instruction=instruction,
            reason=result["classification"]["reason"],
            failing="\n".join(attempts[-1].get("failing", [])) or "(none recorded)",
        )
    )
    return rewrite(runner, instruction, prompt)


def rewrite(runner, instruction: str, prompt: str) -> dict:
    from factory.stages import spec

    reply = runner.run("repair", [{"role": "user", "content": prompt}])
    new = spec.strip_fence(reply.text)
    before = [(r["id"], r["tag"]) for r in spec.parse_requirements(instruction)]
    after_reqs = spec.parse_requirements(new)
    problems = spec.problems(new, after_reqs)
    if [(r["id"], r["tag"]) for r in after_reqs] != before:
        problems.append(
            f"requirements changed: {before} -> {[(r['id'], r['tag']) for r in after_reqs]}"
        )
    return {"ok": not problems, "instruction": new, "problems": problems}


def as_gate_failure(result: dict) -> dict:
    """The G8 failure in the shape repair reads: only the classification, never C's patch."""
    cls = result["classification"]
    detail = {
        "reason": cls["reason"],
        "failing": result["attempts"][-1].get("failing", []),
    }
    return {
        "gate": "G8",
        "pass": False,
        "checks": {cls["class"]: {"pass": False, "detail": detail}},
    }

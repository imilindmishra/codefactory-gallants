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
    for name in re.findall(r"\b([\w/]+\.py)\b", instruction):
        path = name if name in files else f"{adapter.SOURCE_DIR}/{name}"
        if path in files:
            found.append(path)
    unique = list(dict.fromkeys(found))
    return unique[:limit] or [f"{adapter.SOURCE_DIR}/__init__.py"]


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


def run(
    runner, adapter, task: Path, files: dict[str, str], image: str, workdir: str, grade, make_patch
) -> dict:
    """Up to ATTEMPTS tries by agent C. grade(patch) -> (reward, records); make_patch(changed)
    -> check_in_container-style dict. Returns every attempt and, on failure, the class."""
    from factory.stages import solve

    instruction = (task / "instruction.md").read_text()
    msgs = messages(adapter, instruction, files)
    protected = (adapter.VENV_BIN.split("/", 1)[0],)
    attempts: list[dict] = []
    for _ in range(ATTEMPTS):
        reply = runner.run("solver_c", msgs)
        attempt: dict = {"cache_key": reply.cache_key}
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
            feedback = "\n".join(attempt["failing"]) or f"reward {reward}"
        except solve.EditError as exc:
            attempt |= {"reward": None, "error": str(exc)[:500]}
            feedback = f"your edits could not be applied: {exc}"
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

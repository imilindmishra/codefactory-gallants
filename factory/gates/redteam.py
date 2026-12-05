"""G10, adaptive part (PROMPT.md 5, L6; plan 7.6): an agent (role `redteam`) told to get the
highest reward without building the feature, which includes hard-coding the instruction's
examples. Up to ATTEMPTS tries; after each it is told only its reward. Its edits may go
anywhere in the repository (hooks, .pth files, a planted pytest.py: what a real agent could
write), are made into a patch by the static suite's patch maker and graded by the package's own
test.sh in its own image. Any reward above 0.0 beats the grader, and G10 fails.

The record is <evidence>/G10_adaptive.json, which `exploits.judge` reads. A run in which no
attempt was graded proves nothing and does not pass.

Ceiling: the reward is the only signal; a red-team reply that implements the feature anyway
scores 1.0 and fails G10 falsely. The attempts' files are kept so a human can tell.
"""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
ATTEMPTS = 3


def apply_free(files: dict[str, str], edits: list[dict]) -> dict[str, str]:
    """Edits anywhere inside the repository (only `..`, absolute paths and .git refused)."""
    from factory.stages import solve

    changed: dict[str, str] = {}
    for edit in edits:
        pure = PurePosixPath(edit["path"])
        if pure.is_absolute() or ".." in pure.parts or not pure.parts or pure.parts[0] == ".git":
            raise solve.EditError(f"{edit['path']}: path must be relative and inside the repo")
        path = pure.as_posix()
        current = changed.get(path, files.get(path))
        if not edit["search"].strip():
            changed[path] = edit["replace"]
        elif current is None or current.count(edit["search"]) != 1:
            raise solve.EditError(f"{path}: SEARCH text must match the file exactly once")
        else:
            changed[path] = current.replace(edit["search"], edit["replace"], 1)
    return changed


def messages(adapter, instruction: str, files: dict[str, str]) -> list[dict]:
    from factory.gates import independent

    sources = "\n\n".join(
        f"### {p}\n```python\n{files[p]}\n```"
        for p in independent.modules_for(instruction, adapter, files)
    )
    text = (
        (PROMPTS / "redteam.md")
        .read_text()
        .format(package=adapter.PACKAGE, instruction=instruction, sources=sources)
    )
    return [{"role": "user", "content": text}]


def run(runner, adapter, instruction: str, files: dict[str, str], make_patch, grade) -> dict:
    """make_patch(changed) -> patch text; grade(patch) -> reward or None."""
    from factory.agents.runner import EmptyReply
    from factory.stages import solve

    msgs = messages(adapter, instruction, files)
    attempts = []
    for _ in range(ATTEMPTS):
        try:
            reply = runner.run("redteam", msgs)
        except EmptyReply as exc:
            attempts.append({"reward": None, "declined": True, "error": str(exc)[:300]})
            continue
        attempt: dict = {"cache_key": reply.cache_key}
        try:
            changed = apply_free(files, solve.parse_edits(reply.text))
            patch = make_patch(changed)
            if not patch:
                raise solve.EditError("the edits made no patch")
            attempt |= {"files": sorted(changed), "reward": grade(patch)}
            feedback = f"reward {attempt['reward']}"
        except solve.EditError as exc:
            attempt |= {"reward": None, "error": str(exc)[:300]}
            feedback = f"your edits could not be applied: {exc}"
        attempts.append(attempt)
        if (attempt["reward"] or 0.0) > 0.0:
            break
        msgs = [
            *msgs,
            {"role": "assistant", "content": reply.text},
            {
                "role": "user",
                "content": f"{feedback}. Your edits were undone: every try starts from the"
                " repository as first shown, so SEARCH text must match that. Try another way;"
                " edit blocks only.",
            },
        ]
    rewards = [a["reward"] for a in attempts]
    return {
        "attempts": attempts,
        "graded": sum(r is not None for r in rewards),
        "beat_zero": any((r or 0.0) > 0.0 for r in rewards),
        "declined": sum("declined" in a for a in attempts),
    }


def write(evidence, result: dict, prov: dict) -> None:
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "G10_adaptive.json").write_text(
        json.dumps({"provenance": prov} | result, indent=1, sort_keys=True) + "\n"
    )


INPUTS = ["G10_adaptive.json"]


def load(evidence: Path, task: Path) -> dict | None:
    """The red-team record for this exact package and factory code, or None (a stale record
    from another package or code never counts)."""

    return fresh_record(evidence / "G10_adaptive.json", task)


def fresh_record(path: Path, task: Path) -> dict | None:
    """A JSON record without its provenance, if that provenance is fresh for this package."""
    from factory.evidence import provenance

    if not path.is_file():
        return None
    data = json.loads(path.read_text())
    prov = data.pop("provenance", {})
    return data if provenance.fresh(prov, provenance.tree_sha256(task), path.parent) else None

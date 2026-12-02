"""Wrong implementations for G6: one plausible wrong patch per NEW requirement.

The `wrong_impl` agent sees the instruction and the reference implementation and is asked to
violate exactly one NEW requirement. Its edits are applied to the reference files and checked
in the task image like solver A's (the repo's stable tests must still pass, so the patch
"breaks only that requirement" outside the feature). Patches are saved as evidence, never in
the shipped package, so `make verify` can replay them without a model.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path

from factory.stages import solve, spec

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "wrong.md"


def patched_files(base: dict[str, str], patch: str) -> dict[str, str]:
    """The files the patch touches, as they are after applying it to the base files."""
    paths = sorted(set(re.findall(r"^\+\+\+ b/(\S+)", patch, re.M)))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for path in paths:
            if path in base:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(base[path])
        (root / "change.patch").write_text(patch)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(
            ["git", "-C", str(root), "apply", "--binary", "change.patch"],
            check=True,
            capture_output=True,
        )
        return {p: (root / p).read_text() for p in paths if (root / p).exists()}


def messages(adapter, instruction: str, requirement: dict, ref: dict[str, str]) -> list[dict]:
    sources = "\n\n".join(f"### {p}\n```python\n{t}\n```" for p, t in sorted(ref.items()))
    prompt = PROMPT.read_text().format(
        package=adapter.PACKAGE,
        rid=requirement["id"],
        requirement=f"{requirement['id']} ({requirement['tag']}): {requirement['text']}",
        instruction=instruction,
        sources=sources,
    )
    return [{"role": "user", "content": prompt}]


def make(
    runner,
    config: dict,
    adapter,
    task: Path,
    base: dict[str, str],
    image: str,
    stable: list[str],
    out_dir: Path,
) -> dict:
    """Write out_dir/<R>.patch for each NEW requirement; returns per-requirement results."""
    instruction = (task / "instruction.md").read_text()
    reqs = [r for r in spec.parse_requirements(instruction) if r["tag"] == "NEW"]
    ref = patched_files(base, (task / "solution" / "solution.patch").read_text())
    protected = (adapter.VENV_BIN.split("/", 1)[0],)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = {}
    for req in reqs:
        reply = runner.run("wrong_impl", messages(adapter, instruction, req, ref))
        result: dict = {"requirement": req["id"], "cache_key": reply.cache_key}
        try:
            edits = solve.parse_edits(reply.text)
            wrong = {
                **ref,
                **solve.apply_edits(
                    {**base, **ref}, edits, adapter.TESTS_DIR, protected, (adapter.TEST_CONFIG,)
                ),
            }
        except solve.EditError as exc:
            results[req["id"]] = result | {"ok": False, "problems": [str(exc)]}
            continue
        checked = solve.check_in_container(
            image, config["environment"]["workdir"], adapter, wrong, stable
        )
        if not checked["ok"]:
            failed = sorted(checked.get("regressions_failed", {}))[:10]
            problems = [checked.get("error") or f"breaks the repo's own tests: {failed}"]
            results[req["id"]] = result | {"ok": False, "problems": problems}
            continue
        (out_dir / f"{req['id']}.patch").write_text(checked["patch"])
        results[req["id"]] = result | {"ok": True, "patch_file": f"{req['id']}.patch"}
    (out_dir / "wrong.json").write_text(
        json.dumps(
            {"runner": getattr(runner, "kind", "live"), "results": results},
            indent=1,
            sort_keys=True,
        )
        + "\n"
    )
    return results

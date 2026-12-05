"""Wrong implementations for G6: one plausible wrong patch per NEW requirement.

The `wrong_impl` agent sees the instruction and the reference implementation and is asked to
violate exactly one NEW requirement. Its edits are applied to the reference files and checked
in the task image like solver A's (the repo's stable tests must still pass, so the patch
"breaks only that requirement" outside the feature). Patches are saved as evidence, never in
the shipped package, so `make verify` can replay them without a model.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

from factory import prompts, testrun
from factory.evidence import provenance
from factory.stages import solve, spec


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
    fence = testrun.code_fence(adapter)
    sources = "\n\n".join(f"### {p}\n```{fence}\n{t}\n```" for p, t in sorted(ref.items()))
    template = prompts.path(adapter, "wrong").read_text()
    prompt = template.format(
        package=adapter.PACKAGE,
        rid=requirement["id"],
        requirement=f"{requirement['id']} ({requirement['tag']}): {requirement['text']}",
        instruction=instruction,
        sources=sources,
    )
    return [{"role": "user", "content": prompt}]


ATTEMPTS = 3  # 2 lost requirements in the first live five-task run


def grade(task: Path, requirement: str, patch: str) -> list[str]:
    """G6's verdict on one wrong patch, replayed through the package's test.sh in its image:
    caught by its requirement's tests, breaks nothing else, and partly implements the
    requirement (passes a whole test function of it). Empty when it would hold."""
    from factory.gates import core, determinism, wrong_impl

    rc, tail, image = core.package_image(task)
    if rc:
        raise RuntimeError(f"image build failed:\n{tail}")
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task / "tests" / "pass_to_pass.json").read_text())
    graded = determinism._run_test_sh(image, task, patch, {})
    result = {
        "present": True,
        "reward": graded["reward"],
        "tests": determinism._records(graded["junit"], f2p, p2p)["tests"],
    }
    checks = wrong_impl.judge({requirement: result})["checks"]
    return [
        f"{name}: {json.dumps(c['detail'])[:600]}" for name, c in checks.items() if not c["pass"]
    ]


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
    protected = testrun.protected(adapter)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("*.patch"):  # an earlier round's patch is graded as if new
        stale.unlink()
    results = {}
    for req in reqs:
        msgs = messages(adapter, instruction, req, ref)
        attempts = []
        for _ in range(ATTEMPTS):
            reply = runner.run("wrong_impl", msgs)
            problems, patch = _attempt(reply.text, base, ref, adapter, protected, image, config,
                                       stable, task, req["id"])  # fmt: skip
            attempts.append({"cache_key": reply.cache_key, "problems": problems})
            if not problems:
                break
            msgs = [
                *msgs,
                {"role": "assistant", "content": reply.text},
                {
                    "role": "user",
                    "content": "Rejected:\n- " + "\n- ".join(problems)
                    + "\nReply again with edit blocks against the correct implementation.",
                },
            ]  # fmt: skip
        result: dict = {"requirement": req["id"], "attempts": attempts}
        if problems:
            results[req["id"]] = result | {"ok": False, "problems": problems}
            continue
        (out_dir / f"{req['id']}.patch").write_text(patch)
        results[req["id"]] = result | {
            "ok": True,
            "patch_file": f"{req['id']}.patch",
            # verify ties the saved patch to this record and its cached reply (M5 review 3).
            "patch_sha256": hashlib.sha256(patch.encode()).hexdigest(),
        }
    (out_dir / "wrong.json").write_text(
        json.dumps(
            {
                "runner": getattr(runner, "kind", "live"),
                "results": results,
                "provenance": provenance.provenance(task),
            },
            indent=1,
            sort_keys=True,
        )
        + "\n"
    )
    return results


def _attempt(text, base, ref, adapter, protected, image, config, stable, task, rid):
    """(problems, patch) for one wrong_impl reply: it must apply, keep the repo's own tests
    passing, and hold under G6 when replayed through test.sh (grade)."""
    try:
        edits = solve.parse_edits(text)
        wrong = {
            **ref,
            **solve.apply_edits(
                {**base, **ref}, edits, adapter.TESTS_DIR, protected, (adapter.TEST_CONFIG,)
            ),
        }
    except solve.EditError as exc:
        return [str(exc)], None
    checked = solve.check_in_container(
        image, config["environment"]["workdir"], adapter, wrong, stable
    )
    if not checked["ok"]:
        failed = sorted(checked.get("regressions_failed", {}))[:10]
        return [checked.get("error") or f"breaks the repo's own tests: {failed}"], None
    return grade(task, rid, checked["patch"]), checked["patch"]

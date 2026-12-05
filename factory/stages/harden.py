"""The G7 hardening loop: surviving mutants go to agent B, which writes new tests.

B sees the instruction, the base source, its own tests and, for each survivor, the one line the
mutant changed: PROMPT.md asks that a survivor trigger a new test from B, and that single line is
what B needs to aim a test. New tests must be new files and pass every test-writing rule; the
caller then reruns G2-G4 (and G7) on the re-packaged task.
"""

from __future__ import annotations

from factory import prompts, testrun
from factory.agents.runner import stable_text
from factory.stages import testgen


def messages(
    config: dict,
    adapter,
    state: dict,
    card: dict,
    base_files: dict[str, str],
    survivors: list[dict],
) -> list[dict]:
    base = testgen.messages(config, adapter, state["instruction"], card, base_files)[0]
    sources = base["content"].split("## Current source of the modules involved", 1)[-1].strip()
    lines = "\n".join(
        f"- {s['family']} at {s.get('path', '')}:{s['line']}: `{s['original']}` became "
        f"`{s['mutated']}`"
        for s in survivors
    )
    fence = testrun.code_fence(adapter)
    tests = "\n\n".join(f"### {p}\n```{fence}\n{t}\n```" for p, t in sorted(state["tests"].items()))
    template = prompts.path(adapter, "harden").read_text()
    prompt = template.format(
        package=adapter.PACKAGE,
        tests_dir=adapter.TESTS_DIR,
        survivors=stable_text(lines),
        instruction=state["instruction"],
        sources=sources,
        tests=tests,
    )
    return [{"role": "user", "content": prompt}]


def harden(
    runner,
    config: dict,
    adapter,
    state: dict,
    survivors: list[dict],
    *,
    card: dict,
    base_files: dict[str, str],
    known: set[str],
    image: str,
) -> dict:
    """One hardening round; returns the combined tests and their lists, or problems."""
    if not survivors:
        return {"ok": True, "tests": state["tests"], "added": [], "unchanged": True}
    reply = runner.run("testgen_b", messages(config, adapter, state, card, base_files, survivors))
    new = testgen.parse_files(reply.text)
    clash = sorted(set(new) & set(state["tests"]))
    if clash:
        return {"ok": False, "problems": [f"hardening must add new files, not edit {clash}"]}
    combined = {**state["tests"], **new}
    existing = {p for p in base_files if p.startswith(adapter.TESTS_DIR + "/")}
    problems = ([] if new else ["no FILE blocks found"]) + testgen.check(
        combined,
        rules=adapter,
        existing=existing,
        tests_dir=adapter.TESTS_DIR,
        package=adapter.PACKAGE,
        known=known,
        requirements=state["requirements"],
        instruction=state["instruction"],
    )
    if problems:
        return {"ok": False, "problems": problems}
    nodeids, error = testgen.collect(image, config["environment"]["workdir"], adapter, combined)
    if error:
        return {"ok": False, "problems": [f"collection failed: {stable_text(error)}"]}
    if thin := testgen.thin_requirements(nodeids, state["requirements"]):
        return {"ok": False, "problems": thin}
    f2p, p2p = testgen.split_lists(nodeids, state["requirements"])
    return {
        "ok": True,
        "tests": combined,
        "added": sorted(new),
        "fail_to_pass": f2p,
        "pass_to_pass": p2p,
        "unchanged": False,
    }

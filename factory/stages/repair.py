"""Repair: at most MAX_ROUNDS rounds from a gate report, then the candidate is rejected.

Repair is split by who may see what (PROMPT.md section 4):
- source repair (`repair` role) sees the failed checks, the instruction and the reference
  implementation, and may edit only library files;
- test repair (`testgen_b` role, agent B) sees the failed checks, the instruction, the base
  source and its own tests, never the reference implementation, and may edit only those tests.
Which runs depends on the gate that failed: G3 (oracle) and a failed patch apply call for source
repair, G2 and G1's test checks for test repair; G3 is ambiguous (the patch or an over-strict
test), so both run and either may answer NO CHANGE. Source edits go through the in-image
regression check, test edits through every agent-B rule and collection, and the result is
packaged and gated again: nothing here weakens a gate.
"""

from __future__ import annotations

import re

from factory import prompts, testrun
from factory.agents.runner import stable_text
from factory.stages import solve, testgen

MAX_ROUNDS = 2  # PROMPT.md section 4
NO_CHANGE = "NO CHANGE"
SOURCE_CHECKS = {("G1", "patch_applies_to_clean_checkout")}
TEST_CHECKS = {
    ("G1", "every_listed_test_is_collected"),
    ("G1", "no_network_or_credentials_in_tests"),
    # A test function no stub of the feature fails (M4 review 5): only rewriting it helps.
    ("G7", "every_new_test_function_fails_a_stub"),
    # G8: tests that check what the instruction does not ask for (7.1b).
    ("G8", "over_strict_test"),
    # G6: tests that couple requirements or let a wrong implementation through.
    ("G6", "each_wrong_patch_breaks_only_its_requirement"),
    ("G6", "each_wrong_patch_is_caught_by_its_requirement"),
    ("G6", "every_new_requirement_has_a_wrong_patch"),
    ("G6", "wrong_patch_problems_by_requirement"),
}


def report_text(gate_results: list[dict], limit: int = 6000) -> str:
    """The failed checks of every gate, with their details, for the repair prompts."""
    lines = []
    for result in gate_results:
        for name, check in result["checks"].items():
            if not check["pass"]:
                lines.append(f"- {result['gate']} {name}: {str(check['detail'])[:800]}")
    text = stable_text("\n".join(lines)) or "- (no failed checks)"
    return text if len(text) <= limit else text[:limit] + "\n[truncated]"


def needs(gate_results: list[dict]) -> tuple[bool, bool]:
    """(source repair, test repair) for the failed checks."""
    failed = {
        (r["gate"], name) for r in gate_results for name, c in r["checks"].items() if not c["pass"]
    }
    source = any(g == "G3" for g, _ in failed) or bool(failed & SOURCE_CHECKS)
    tests = any(g in ("G2", "G3") for g, _ in failed) or bool(failed & TEST_CHECKS)
    return source, tests


def _block(adapter, files: dict[str, str]) -> str:
    fence = testrun.code_fence(adapter)
    return "\n\n".join(f"### {p}\n```{fence}\n{t}\n```" for p, t in sorted(files.items()))


def source_messages(adapter, state: dict, report: str) -> list[dict]:
    prompt = (
        prompts.path(adapter, "repair")
        .read_text()
        .format(
            package=adapter.PACKAGE,
            report=report,
            instruction=state["instruction"],
            sources=_block(adapter, state["src"]) or "(none)",
        )
    )
    return [{"role": "user", "content": prompt}]


def test_messages(
    config: dict, adapter, state: dict, card: dict, base_files: dict[str, str], report: str
) -> list[dict]:
    base = testgen.messages(config, adapter, state["instruction"], card, base_files)[0]
    sources = base["content"].split("## Current source of the modules involved", 1)[-1].strip()
    prompt = (
        prompts.path(adapter, "repair_tests")
        .read_text()
        .format(
            package=adapter.PACKAGE,
            report=report,
            instruction=state["instruction"],
            sources=sources,
            tests=_block(adapter, state["tests"]) or "(none)",
        )
    )
    return [{"role": "user", "content": prompt}]


def _edits(text: str) -> list[dict] | None:
    """Edit blocks, or None for NO CHANGE. Models often explain a NO CHANGE on the lines after
    it (first live five-task run: three tasks lost to "no edit blocks found"), so a reply whose
    first line is NO CHANGE and that has no edit blocks means no change."""
    if re.match(r"\s*no change\b", text, re.I) and not solve._BLOCK.search(text):
        return None
    return solve.parse_edits(text)


def repair(
    runner,
    config: dict,
    adapter,
    state: dict,
    gate_results: list[dict],
    *,
    round_no: int,
    card: dict,
    base_files: dict[str, str],
    known: set[str],
    image: str,
    stable: list[str],
) -> dict:
    """One repair round. state: instruction, requirements, src, tests, patch.
    stable must already exclude the task's superseded tests; repair never supersedes more.

    Returns {"ok": True, "state", "patch", "fail_to_pass", "pass_to_pass"} or
    {"ok": False, "problems": [...]}.
    """
    if round_no > MAX_ROUNDS:
        return {"ok": False, "problems": [f"repair limit reached ({MAX_ROUNDS} rounds)"]}
    fix_source, fix_tests = needs(gate_results)
    if not (fix_source or fix_tests):
        return {"ok": False, "problems": ["no failed check that repair can address"]}
    report = report_text(gate_results)
    tests_dir = adapter.TESTS_DIR
    protected = testrun.protected(adapter)
    src, tests, patch = dict(state["src"]), dict(state["tests"]), state["patch"]
    changed_src = changed_tests = False
    try:
        if fix_source:
            edits = _edits(runner.run("repair", source_messages(adapter, state, report)).text)
            if edits:
                current = {**base_files, **src}
                src |= solve.apply_edits(
                    current, edits, tests_dir, protected, (adapter.TEST_CONFIG,)
                )
                changed_src = True
        if fix_tests:
            msgs = test_messages(config, adapter, state, card, base_files, report)
            edits = _edits(runner.run("testgen_b", msgs).text)
            for edit in edits or []:
                path = edit["path"]
                if path not in tests:
                    raise solve.EditError(f"{path}: only your own test files may be edited")
                text = tests[path]
                if not edit["search"].strip() or text.count(edit["search"]) != 1:
                    raise solve.EditError(f"{path}: SEARCH text must match the test file once")
                tests[path] = text.replace(edit["search"], edit["replace"], 1)
                changed_tests = True
    except solve.EditError as exc:
        return {"ok": False, "problems": [str(exc)]}
    if not (changed_src or changed_tests):
        return {"ok": False, "problems": ["repair proposed no change"]}
    existing = {p for p in base_files if p.startswith(tests_dir + "/")}
    problems = testgen.check(
        tests,
        rules=adapter,
        existing=existing,
        tests_dir=tests_dir,
        package=adapter.PACKAGE,
        known=known,
        requirements=state["requirements"],
        instruction=state["instruction"],
    )
    if problems:
        return {"ok": False, "problems": problems}
    workdir = config["environment"]["workdir"]
    if changed_src:
        checked = solve.check_in_container(image, workdir, adapter, src, stable)
        if not checked["ok"]:
            failed = list(checked.get("regressions_failed", {}))[:20]
            return {
                "ok": False,
                "problems": [checked.get("error") or f"regressions failed: {failed}"],
            }
        patch = checked["patch"]
    nodeids, error = testgen.collect(image, workdir, adapter, tests)
    if error:
        return {"ok": False, "problems": [f"collection failed: {stable_text(error)}"]}
    if thin := testgen.thin_requirements(nodeids, state["requirements"]):
        return {"ok": False, "problems": thin}
    f2p, p2p = testgen.split_lists(nodeids, state["requirements"])
    new_state = {**state, "src": src, "tests": tests, "patch": patch}
    return {
        "ok": True,
        "state": new_state,
        "patch": patch,
        "fail_to_pass": f2p,
        "pass_to_pass": p2p,
        "round": round_no,
    }

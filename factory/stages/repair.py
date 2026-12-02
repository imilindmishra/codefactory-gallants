"""Repair: at most MAX_ROUNDS rounds from a gate report, then the candidate is rejected.

The `repair` agent sees the failed checks, the instruction, the library files the reference
patch changed and the feature tests, and replies with edit blocks. Source edits go through the
same in-image regression check as solver A; test edits through every agent-B rule and
collection. Nothing here weakens a gate: the repaired candidate is packaged and gated again.
"""

from __future__ import annotations

from pathlib import Path

from factory.agents.runner import stable_text
from factory.stages import solve, testgen

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "repair.md"
MAX_ROUNDS = 2  # PROMPT.md section 4


def report_text(gate_results: list[dict], limit: int = 6000) -> str:
    """The failed checks of every gate, with their details, for the repair prompt."""
    lines = []
    for result in gate_results:
        for name, check in result["checks"].items():
            if not check["pass"]:
                lines.append(f"- {result['gate']} {name}: {str(check['detail'])[:800]}")
    text = stable_text("\n".join(lines)) or "- (no failed checks)"
    return text if len(text) <= limit else text[:limit] + "\n[truncated]"


def messages(config: dict, adapter, state: dict, report: str) -> list[dict]:
    src = "\n\n".join(f"### {p}\n```python\n{t}\n```" for p, t in sorted(state["src"].items()))
    tests = "\n\n".join(f"### {p}\n```python\n{t}\n```" for p, t in sorted(state["tests"].items()))
    prompt = PROMPT.read_text().format(
        package=adapter.PACKAGE,
        report=report,
        instruction=state["instruction"],
        sources=src or "(none)",
        tests=tests or "(none)",
    )
    return [{"role": "user", "content": prompt}]


def repair(
    runner,
    config: dict,
    adapter,
    state: dict,
    gate_results: list[dict],
    *,
    round_no: int,
    base_files: dict[str, str],
    known: set[str],
    image: str,
    stable: list[str],
) -> dict:
    """One repair round. state: instruction, requirements, src (changed library files), tests.
    stable must already exclude the task's superseded tests; repair never supersedes more.

    Returns {"ok": True, "state": new_state, "patch": ...} or {"ok": False, "problems": [...]}.
    """
    if round_no > MAX_ROUNDS:
        return {"ok": False, "problems": [f"repair limit reached ({MAX_ROUNDS} rounds)"]}
    reply = runner.run("repair", messages(config, adapter, state, report_text(gate_results)))
    tests_dir = adapter.TESTS_DIR
    protected = (adapter.VENV_BIN.split("/", 1)[0],)
    try:
        edits = solve.parse_edits(reply.text)
    except solve.EditError as exc:
        return {"ok": False, "problems": [str(exc)], "cache_key": reply.cache_key}
    test_edits = [e for e in edits if e["path"] in state["tests"]]
    src_edits = [e for e in edits if e["path"] not in state["tests"]]
    try:
        current_src = {**base_files, **state["src"]}
        src = {
            **state["src"],
            **solve.apply_edits(
                current_src, src_edits, tests_dir, protected, (adapter.TEST_CONFIG,)
            ),
        }
        tests = {**state["tests"]}
        for edit in test_edits:
            path, text = edit["path"], tests[edit["path"]]
            if not edit["search"].strip() or text.count(edit["search"]) != 1:
                raise solve.EditError(f"{path}: SEARCH text must match the test file once")
            tests[path] = text.replace(edit["search"], edit["replace"], 1)
    except solve.EditError as exc:
        return {"ok": False, "problems": [str(exc)], "cache_key": reply.cache_key}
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
        return {"ok": False, "problems": problems, "cache_key": reply.cache_key}
    workdir = config["environment"]["workdir"]
    checked = solve.check_in_container(image, workdir, adapter, src, stable)
    if not checked["ok"]:
        failed = list(checked.get("regressions_failed", {}))[:20]
        return {
            "ok": False,
            "cache_key": reply.cache_key,
            "problems": [checked.get("error") or f"regressions failed: {failed}"],
        }
    nodeids, error = testgen.collect(image, workdir, adapter, tests)
    if error:
        return {
            "ok": False,
            "problems": [f"collection failed: {error}"],
            "cache_key": reply.cache_key,
        }
    f2p, p2p = testgen.split_lists(nodeids, state["requirements"])
    new_state = {**state, "src": src, "tests": tests}
    return {
        "ok": True,
        "state": new_state,
        "patch": checked["patch"],
        "fail_to_pass": f2p,
        "pass_to_pass": p2p,
        "cache_key": reply.cache_key,
        "round": round_no,
    }

"""LLM-written semantic mutants with two-model equivalence triage (plan 7.5a).

The AST mutator (G7) makes syntactic mutants; this asks a model (role `mutant`) for believable
semantic mistakes on the lines the reference patch adds. Each mutant edits one file of the
reference; one that does not apply, changes nothing, or touches tests or the test config is
discarded with its reason. The rest run against the feature tests exactly as G7's mutants do
(`mutation.run_mutants`).

Triage: a mutant whose AST equals the reference is equivalent with no model. A surviving mutant
is shown, as a diff with the instruction, to two models (roles `triage_a` and `triage_b`,
configured on different models). It is equivalent only when both say so; a disagreement or an
unparsable answer counts it as a real survivor. The gate: at least 90% of non-equivalent
mutants killed, as G7.
"""

from __future__ import annotations

import ast
import difflib
import json
import re
from pathlib import Path

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
COUNT = 8
TRIAGE_ROLES = ("triage_a", "triage_b")
_HEADER = re.compile(r"^MUTANT:[ \t]*(.*)$", re.M)


def _sources(ref: dict[str, str], paths: list[str]) -> str:
    return "\n\n".join(f"### {p}\n```python\n{ref[p]}\n```" for p in paths)


def propose(runner, adapter, instruction: str, ref: dict[str, str], paths: list[str]) -> tuple:
    """(valid mutants [{id, path, source, description, diff, equivalent}], discarded)."""
    from factory.stages import solve

    prompt = (PROMPTS / "semantic_mutants.md").read_text().format(
        package=adapter.PACKAGE, count=COUNT, instruction=instruction,
        sources=_sources(ref, paths),
    )  # fmt: skip
    reply = runner.run("mutant", [{"role": "user", "content": prompt}])
    heads = list(_HEADER.finditer(reply.text))
    protected = (adapter.VENV_BIN.split("/", 1)[0],)
    found, discarded = [], []
    for i, head in enumerate(heads):
        body = reply.text[head.end() : heads[i + 1].start() if i + 1 < len(heads) else None]
        mid, desc = f"s{i + 1:03d}", head[1].strip()
        try:
            changed = solve.apply_edits(
                ref, solve.parse_edits(body), adapter.TESTS_DIR, protected, (adapter.TEST_CONFIG,)
            )
            diffs = {p: t for p, t in changed.items() if t != ref.get(p)}
            if len(diffs) != 1:
                raise solve.EditError(f"a mutant must change exactly one file, not {len(diffs)}")
            ((path, source),) = diffs.items()
            if path not in paths:
                raise solve.EditError(f"{path} is not a file the reference changes")
            tree_same = ast.dump(ast.parse(source)) == ast.dump(ast.parse(ref[path]))
        except (solve.EditError, SyntaxError) as exc:
            discarded.append({"id": mid, "description": desc, "reason": str(exc)[:300]})
            continue
        diff = "".join(
            difflib.unified_diff(
                ref[path].splitlines(keepends=True), source.splitlines(keepends=True),
                f"a/{path}", f"b/{path}",
            )
        )  # fmt: skip
        old, new = ref[path].splitlines(), source.splitlines()
        line = next((n + 1 for n, (a, b) in enumerate(zip(old, new, strict=False)) if a != b),
                    min(len(old), len(new)) + 1)  # fmt: skip
        found.append({
            "id": mid, "path": path, "line": line, "source": source, "description": desc,
            "diff": diff,
            "family": "semantic", "equivalent": "identical AST" if tree_same else None,
        })  # fmt: skip
    return found, discarded


def triage(runner, adapter, instruction: str, mutant: dict) -> dict:
    """Two models' verdicts on one survivor; equivalent only if both say true."""
    prompt = (
        (PROMPTS / "mutant_triage.md")
        .read_text()
        .format(package=adapter.PACKAGE, instruction=instruction, diff=mutant["diff"])
    )
    verdicts = {}
    for role in TRIAGE_ROLES:
        reply = runner.run(role, [{"role": "user", "content": prompt}])
        try:
            data = json.loads(re.search(r"\{.*\}", reply.text, re.S)[0])
            eq = data.get("equivalent")
            verdicts[role] = {"equivalent": eq if isinstance(eq, bool) else None,
                              "reason": str(data.get("reason", ""))[:500]}  # fmt: skip
        except (TypeError, json.JSONDecodeError):
            verdicts[role] = {"equivalent": None, "reason": f"unparsable: {reply.text[:200]}"}
    both = all(v["equivalent"] is True for v in verdicts.values())
    return {"equivalent": both, "verdicts": verdicts}


def run(runner, adapter, task: Path, ref: dict[str, str], paths: list[str], execute) -> dict:
    """execute(found) -> mutation.run_mutants-style {baseline, mutants}."""
    instruction = (task / "instruction.md").read_text()
    found, discarded = propose(runner, adapter, instruction, ref, paths)
    result = execute(found) if found else {"baseline": {}, "mutants": []}
    for m in result["mutants"]:
        if not m["killed"] and not m["equivalent"]:
            m["triage"] = triage(runner, adapter, instruction, m)
            if m["triage"]["equivalent"]:
                m["equivalent"] = "both triage models"
    return result | {"discarded": discarded}


def judge(result: dict) -> dict:
    """G7's verdict over the semantic mutants (stub and weak-function checks are G7's own)."""
    from factory.gates import mutation

    gate = mutation.judge(result, functions={})
    del gate["checks"]["every_new_test_function_fails_a_stub"]
    gate["pass"] = all(c["pass"] for c in gate["checks"].values())
    return gate | {"gate": "G7_semantic", "discarded": result.get("discarded", [])}

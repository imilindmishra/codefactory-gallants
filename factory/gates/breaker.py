"""`factory break` (plan 9.2): one line of the reference patch, changed by the user, run against
the task's feature tests in the package's image; names the requirement-tagged tests that catch it.

The change runs as one mutant through G7's runner (`mutation.run_mutants`), so it is graded the
way every mutant is: reference patch applied, feature tests added, a baseline that must pass.
"""

from __future__ import annotations

import ast
import difflib
import hashlib

from factory.gates import mutation, mutator
from factory.gates.trace import requirement_of
from factory.stages import wrong


def mutant(base: dict[str, str], patch: str, path: str, line: int, text: str) -> dict:
    """The reference file with line `line` replaced by `text` (the original indentation kept
    when `text` has none). ValueError, one line, when the patch does not add that line or the
    change is empty or does not parse."""
    added = mutator.added_lines(patch)
    if not added.get(path):
        changed = sorted(p for p, lines in added.items() if lines)
        raise ValueError(f"the reference patch adds no line to {path}; it changes {changed}")
    if line not in added[path]:
        raise ValueError(
            f"line {line} of {path} is not one the reference patch adds"
            f" (its added lines lie in {min(added[path])}-{max(added[path])})"
        )
    ref = wrong.patched_files(base, patch)[path]
    lines = ref.splitlines(keepends=True)
    old = lines[line - 1].rstrip("\r\n")
    indent = old[: len(old) - len(old.lstrip())] if not text[:1].isspace() else ""
    lines[line - 1] = indent + text.strip("\r\n") + "\n"
    source = "".join(lines)
    if source == ref:
        raise ValueError(f"the change leaves {path} identical")
    if path.endswith(".py"):
        try:
            ast.parse(source)
        except SyntaxError as exc:
            raise ValueError(f"the changed {path} does not parse: {exc.msg}") from exc
    diff = "".join(difflib.unified_diff(ref.splitlines(True), lines, f"a/{path}", f"b/{path}"))
    key = hashlib.sha256(f"{path}:{line}:{text}".encode()).hexdigest()[:12]
    return {"id": f"break_{key}", "path": path, "line": line, "source": source, "diff": diff}


def run(task, adapter, workdir: str, image: str, base: dict[str, str], path, line, text) -> dict:
    patch = (task / "solution" / "solution.patch").read_text()
    m = mutant(base, patch, path, line, text)
    result = mutation.run_mutants(task, adapter, workdir, image, [m])
    bad = {n: o for n, o in result["baseline"].items() if o != "passed"}
    if not result["baseline"] or bad:
        raise RuntimeError(f"the reference patch does not pass its feature tests: {bad}")
    return {
        "path": path,
        "line": line,
        "replace": text,
        "diff": m["diff"],
        "caught": m["killed"],
        "no_report": m.get("no_report", False),
        "caught_by": [{"test": n, "requirement": requirement_of(n)} for n in m["killed_by"]],
    }

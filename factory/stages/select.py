"""Select: five tasks across five subsystems with distinct target mistakes (PROMPT.md 4, 5.1).

A candidate joins the selection only if
  - its subsystem and its target mistake are not already taken: labels compared after folding
    case, punctuation, hyphens and spaces, and the subsystem also by code (no two selected
    tasks touch the same top-level class or function),
  - its own reference solution scores 1.0 on its own tests (the cross matrix diagonal),
  - its solution scores 0.0 on every selected task's tests and theirs 0.0 on its tests (tasks
    are independent: solving one does not solve another),
  - the Jaccard distance between the functions its patch touches and each selected task's is at
    least [select].min_jaccard_distance (tasks do not edit the same code).
Candidates are taken by level (highest first), then name. The cross matrix replays solution i
through task j's own test.sh in task j's image, as an agent's patch is graded.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from factory.gates import mutator
from factory.stages import wrong


def _function_spans(tree: ast.AST) -> list[tuple[int, int, str]]:
    """(first line, last line, Class.function) for every function, nested ones included."""
    spans = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                # A function's span starts at its first decorator (`@property` is part of it).
                start = min([d.lineno for d in child.decorator_list] + [child.lineno])
                spans.append((start, child.end_lineno, f"{prefix}{child.name}"))
                visit(child, f"{prefix}{child.name}.")

    visit(tree, "")
    return spans


def touched_functions(patch: str, base: dict[str, str]) -> set[str]:
    """`path::Class.function` for every function the patch adds lines to (`path::<module>` for
    added lines outside any function)."""
    after = wrong.patched_files(base, patch)
    touched: set[str] = set()
    for path, lines in mutator.added_lines(patch).items():
        if path not in after:
            continue
        spans = _function_spans(ast.parse(after[path]))
        text = after[path].splitlines()
        for line in lines:
            if (
                line > len(text)
                or text[line - 1].strip() in ("",)
                or text[line - 1].lstrip().startswith("#")
            ):
                continue  # blank lines and comments touch no code
            inside = [s for s in spans if s[0] <= line <= s[1]]
            # The innermost function (the latest start) owns the line.
            name = max(inside)[2] if inside else "<module>"
            touched.add(f"{path}::{name}")
    return touched


def jaccard_distance(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    return 1.0 - len(a & b) / len(a | b)


def label(text: str) -> str:
    """A card label for comparison: lower case, every run of punctuation, hyphens, underscores
    and spaces folded to one space ("Off-by-one" == "off by one", "termui" == "Termui ")."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def units(functions: set[str]) -> set[str]:
    """The top-level classes and functions a patch touches (`path::Class` for any method of it):
    the subsystem as the code defines it, whatever the card calls it (M5 review 5)."""
    return {f"{f.split('::', 1)[0]}::{f.split('::', 1)[1].split('.', 1)[0]}" for f in functions}


def choose(
    candidates: list[dict],
    matrix: dict[str, dict[str, float | None]],
    touched: dict[str, set[str]],
    *,
    k: int,
    min_distance: float,
) -> dict:
    """candidates: {name, subsystem, target_mistake, level (int)}; matrix[i][j]: reward of
    solution i on task j. Returns the selected names and, for every other candidate, why not."""
    order = sorted(candidates, key=lambda c: (-c["level"], c["name"]))
    selected: list[dict] = []
    rejected: dict[str, list[str]] = {}
    for c in order:
        name, why = c["name"], []
        if len(selected) >= k:
            why.append(f"selection already has {k} tasks")
        if not c.get("subsystem"):
            why.append("no subsystem recorded")
        if not c.get("target_mistake"):
            why.append("no target mistake recorded")
        if matrix.get(name, {}).get(name) != 1.0:
            why.append(f"its solution scores {matrix.get(name, {}).get(name)} on its own tests")
        for s in selected:
            other = s["name"]
            if c.get("subsystem") and label(c["subsystem"]) == label(s["subsystem"]):
                why.append(f"subsystem {c['subsystem']!r} is taken by {other}")
            shared = units(touched.get(name, set())) & units(touched.get(other, set()))
            if shared:
                why.append(f"touches {sorted(shared)} like {other} (same subsystem in code)")
            if c.get("target_mistake") and label(c["target_mistake"]) == label(s["target_mistake"]):
                why.append(f"target mistake is taken by {other}")
            for i, j in ((name, other), (other, name)):
                score = matrix.get(i, {}).get(j)
                if score != 0.0:
                    why.append(f"solution {i} scores {score} on {j}'s tests (not independent)")
            distance = jaccard_distance(touched.get(name, set()), touched.get(other, set()))
            if distance < min_distance:
                why.append(f"touched-function Jaccard distance to {other} is {distance:.2f}")
        if why:
            rejected[name] = why
        else:
            selected.append(c)
    distances = {
        a["name"]: {
            b["name"]: round(
                jaccard_distance(touched.get(a["name"], set()), touched.get(b["name"], set())), 4
            )
            for b in candidates
        }
        for a in candidates
    }
    return {
        "selected": [c["name"] for c in selected],
        "rejected": rejected,
        "enough": len(selected) >= k,
        "jaccard_distance": distances,
    }


def cross_matrix(tasks: list[Path]) -> dict[str, dict[str, float | None]]:
    """reward of task i's reference solution graded by task j's test.sh in task j's image."""
    from factory.gates import core, determinism

    matrix: dict[str, dict[str, float | None]] = {t.name: {} for t in tasks}
    for j in tasks:
        rc, tail, image = core.package_image(j)
        if rc:
            raise RuntimeError(f"image build failed for {j.name}:\n{tail}")
        for i in tasks:
            patch = (i / "solution" / "solution.patch").read_text()
            matrix[i.name][j.name] = determinism._run_test_sh(image, j, patch, {})["reward"]
    return matrix


def candidate(task: Path, evidence_root: Path) -> dict:
    """A package's selection facts: card fields from task.toml, level certified now."""
    import tomllib

    from factory.gates import levels

    meta = tomllib.loads((task / "task.toml").read_text()).get("metadata", {})
    # Recomputed, never read from an old certificate: stale evidence must not ship.
    cert = levels.certify(task, evidence_root / task.name)
    level = cert.get("level")
    return {
        "name": task.name,
        "subsystem": meta.get("subsystem", ""),
        "target_mistake": meta.get("target_mistake", ""),
        "level": int(level[1:]) if level else -1,
        "ships": bool(cert.get("ships")),
    }


def run(
    tasks: list[Path], base: dict[str, str], evidence_root: Path, *, k: int, min_distance: float
) -> dict:
    """The selection over packages, with its cross matrix and touched functions."""
    candidates = [candidate(t, evidence_root) for t in tasks]
    shipping = [c for c in candidates if c["ships"]]
    touched = {
        t.name: touched_functions((t / "solution" / "solution.patch").read_text(), base)
        for t in tasks
    }
    matrix = cross_matrix([t for t in tasks if t.name in {c["name"] for c in shipping}])
    result = choose(shipping, matrix, touched, k=k, min_distance=min_distance)
    for c in candidates:
        if not c["ships"]:
            result["rejected"][c["name"]] = ["not certified at a shipping level"]
    return result | {
        "candidates": candidates,
        "cross_matrix": matrix,
        "touched_functions": {n: sorted(s) for n, s in touched.items()},
        "k": k,
        "min_jaccard_distance": min_distance,
    }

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
Which rule decides what: sharing a top-level class or function (`units`) is the same subsystem
in code and rejects outright; module-level lines (exports, imports) never do, and only lower the
Jaccard distance, which then decides.
Candidates are taken by level (highest first), then name. The cross matrix replays solution i
through task j's own test.sh in task j's image, as an agent's patch is graded.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from types import ModuleType

from factory import testrun
from factory.gates import mutator
from factory.stages import wrong


def _spans(tree: ast.AST) -> list[tuple[int, int, str]]:
    """(first line, last line, dotted name) for every class and function, nested ones
    included; a span starts at its first decorator (`@property` belongs to its function)."""
    spans = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                start = min([d.lineno for d in child.decorator_list] + [child.lineno])
                spans.append((start, child.end_lineno, f"{prefix}{child.name}"))
                visit(child, f"{prefix}{child.name}.")

    visit(tree, "")
    return spans


def _owners(source: str, lines: set[int]) -> set[str]:
    """The innermost class or function owning each code line (`<module>` outside them);
    blank lines and comments own nothing."""
    try:
        spans = _spans(ast.parse(source))
    except SyntaxError:
        return {"<unparsed>"} if lines else set()
    text = source.splitlines()
    owners = set()
    for line in lines:
        if line > len(text) or not text[line - 1].strip() or text[line - 1].lstrip()[:1] == "#":
            continue
        inside = [s for s in spans if s[0] <= line <= s[1]]
        # Innermost: the latest start, then the shortest span.
        owners.add(max(inside, key=lambda s: (s[0], -s[1]))[2] if inside else "<module>")
    return owners


def _sections(patch: str) -> dict[str, str]:
    """The patch split per file, keyed by its b/ path."""
    out: dict[str, str] = {}
    for part in re.split(r"(?m)^(?=diff --git )", patch):
        if m := re.match(r"diff --git a/(\S+) b/(\S+)", part):
            out[m[2]] = part
    return out


def removed_lines(patch: str) -> dict[str, set[int]]:
    """Line numbers (in the original file) of every line the patch removes, per file."""
    removed: dict[str, set[int]] = {}
    path, line = None, 0
    for text in patch.splitlines():
        if text.startswith("--- "):
            path = text[4:].removeprefix("a/").strip()
            removed.setdefault(path, set())
        elif text.startswith("+++ "):
            continue
        elif text.startswith("@@"):
            line = int(re.search(r"-(\d+)", text)[1])
        elif path and text.startswith("-"):
            removed[path].add(line)
            line += 1
        elif path and text.startswith(" "):
            line += 1
    return removed


def touched_functions(
    patch: str, base: dict[str, str], adapter: ModuleType | None = None
) -> set[str]:
    """`path::Class.function` (or `path::Class` for class-body lines, `path::<module>` outside
    any) for every Python unit the patch adds lines to or removes lines from. Non-Python files
    (CHANGES.md, docs) touch no code and are skipped (M5 review 6)."""
    sections = _sections(patch)
    modules = (
        set(testrun.module_files(adapter, list(sections)))
        if adapter
        else {p for p in sections if p.endswith(".py")}
    )
    owners = getattr(adapter, "owners", _owners)
    py = {
        path: part
        for path, part in sections.items()
        if path in modules and (path in base or "new file mode" in part)
    }
    if not py:
        return set()
    py_patch = "".join(py.values())
    after = wrong.patched_files(base, py_patch)
    touched: set[str] = set()
    for path, lines in mutator.added_lines(py_patch, None).items():
        if path in after:
            touched |= {f"{path}::{o}" for o in owners(after[path], lines)}
    for path, lines in removed_lines(py_patch).items():
        if path in base:
            touched |= {f"{path}::{o}" for o in owners(base[path], lines)}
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
    out = set()
    for f in functions:
        path, name = f.split("::", 1)
        top = name.split(".", 1)[0]
        # Module-level lines (an export in __init__, an import) are shared plumbing, not a
        # subsystem: they count in the Jaccard distance only (M5 review 2).
        if top != "<module>":
            out.add(f"{path}::{top}")
    return out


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


def cross_matrix(
    tasks: list[Path], cells: dict[tuple[str, str], float | None] | None = None
) -> dict[str, dict[str, float | None]]:
    """reward of task i's reference solution graded by task j's test.sh in task j's image.
    cells: a memo kept across calls, keyed by (solution patch sha, task j's package sha), so a
    run that re-selects after every new package grades each pair once (M5 review 2)."""
    import hashlib

    from factory.evidence import provenance
    from factory.gates import core, determinism

    cells = {} if cells is None else cells
    patches = {t.name: (t / "solution" / "solution.patch").read_text() for t in tasks}
    shas = {n: hashlib.sha256(p.encode()).hexdigest() for n, p in patches.items()}
    matrix: dict[str, dict[str, float | None]] = {t.name: {} for t in tasks}
    for j in tasks:
        package = provenance.tree_sha256(j)
        todo = [i for i in tasks if (shas[i.name], package) not in cells]
        if todo:
            rc, tail, image = core.package_image(j)
            if rc:
                raise RuntimeError(f"image build failed for {j.name}:\n{tail}")
            for i in todo:
                graded = determinism._run_test_sh(image, j, patches[i.name], {})
                matrix[i.name][j.name] = graded["reward"]
                # A None reward is a crashed environment, not a result: never memoised, so the
                # next selection grades that pair again (M5 review 3, suspicion 5).
                if graded["reward"] is not None:
                    cells[(shas[i.name], package)] = graded["reward"]
        for i in tasks:
            if j.name not in matrix[i.name]:  # memoised from an earlier call
                matrix[i.name][j.name] = cells[(shas[i.name], package)]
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
    tasks: list[Path],
    base: dict[str, str],
    evidence_root: Path,
    *,
    k: int,
    min_distance: float,
    cells: dict | None = None,
    adapter: ModuleType | None = None,
) -> dict:
    """The selection over packages, with its cross matrix and touched functions."""
    candidates = [candidate(t, evidence_root) for t in tasks]
    shipping = [c for c in candidates if c["ships"]]
    touched = {
        t.name: touched_functions((t / "solution" / "solution.patch").read_text(), base, adapter)
        for t in tasks
    }
    matrix = cross_matrix([t for t in tasks if t.name in {c["name"] for c in shipping}], cells)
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

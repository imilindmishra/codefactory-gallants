"""The factory's own AST mutator (G7): mutants only on the lines the reference patch adds.

Operator families (PROMPT.md section 5): comparison flips, boundary shifts, boolean negation,
constant swaps, return replacement, statement deletion, exception swaps. Each mutant replaces
exactly one node's source span, so its diff is one small change and the rest of the file is
untouched.
"""

from __future__ import annotations

import ast
import copy
import difflib
import re

FLIP = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.GtE,
    ast.GtE: ast.Lt,
    ast.Gt: ast.LtE,
    ast.LtE: ast.Gt,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}
BOUNDARY = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt}


def added_lines(patch: str) -> dict[str, set[int]]:
    """Line numbers (in the patched file) of every line the patch adds, per file."""
    added: dict[str, set[int]] = {}
    path, line = None, 0
    for text in patch.splitlines():
        if text.startswith("+++ "):
            path = text[4:].removeprefix("b/").strip()
            added.setdefault(path, set())
        elif text.startswith("@@"):
            line = int(re.search(r"\+(\d+)", text)[1])
        elif path and text.startswith("+"):
            added[path].add(line)
            line += 1
        elif path and text.startswith(" "):
            line += 1
    return {p: lines for p, lines in added.items() if p.endswith(".py")}


def _variants(node: ast.AST) -> list[tuple[str, ast.AST, ast.AST]]:
    """(operator family, node whose source is replaced, replacement node) for one node."""
    out: list[tuple[str, ast.AST, ast.AST]] = []

    def add(family: str, replacement: ast.AST, target: ast.AST = node) -> None:
        out.append((family, target, replacement))

    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        op = type(node.ops[0])
        for family, table in (("comparison_flip", FLIP), ("boundary_shift", BOUNDARY)):
            if op in table:
                new = copy.deepcopy(node)
                new.ops = [table[op]()]
                add(family, new)
    if isinstance(node, ast.BoolOp):
        new = copy.deepcopy(node)
        new.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        add("boolean_negation", new)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        add("boolean_negation", copy.deepcopy(node.operand))
    if isinstance(node, ast.If | ast.While | ast.IfExp | ast.Assert):
        # Only the condition is replaced, never the whole statement.
        add(
            "boolean_negation",
            ast.UnaryOp(op=ast.Not(), operand=copy.deepcopy(node.test)),
            target=node.test,
        )
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool):
            add("constant_swap", ast.Constant(not value))
        elif isinstance(value, int | float):
            add("constant_swap", ast.Constant(value + 1))
        elif isinstance(value, str):
            add("constant_swap", ast.Constant("" if value else "x"))
    if isinstance(node, ast.Return) and node.value is not None:
        add("return_replacement", ast.Return(value=ast.Constant(None)))
    if isinstance(
        node,
        ast.Expr | ast.Assign | ast.AugAssign | ast.AnnAssign | ast.Return | ast.Raise | ast.Delete,
    ):
        add("statement_deletion", ast.Pass())
    if isinstance(node, ast.Raise) and node.exc is not None:
        target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
        if ast.unparse(target) != "RuntimeError":
            new = copy.deepcopy(node)
            if isinstance(new.exc, ast.Call):
                new.exc.func = ast.Name("RuntimeError")
            else:
                new.exc = ast.Name("RuntimeError")
            add("exception_swap", new)
    return out


def _offset(lines: list[str], lineno: int, col: int) -> int:
    return sum(len(line) for line in lines[: lineno - 1]) + len(
        lines[lineno - 1].encode()[:col].decode(errors="ignore")
    )


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(getattr(body[0], "value", None), ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                ids |= {id(body[0]), id(body[0].value)}
    return ids


def mutants(path: str, source: str, lines: set[int]) -> list[dict]:
    """Every mutant of the nodes that start on an added line, in a fixed order."""
    tree = ast.parse(source)
    docstrings = _docstring_nodes(tree)
    text_lines = source.splitlines(keepends=True)
    found = []
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) not in lines or getattr(node, "end_lineno", None) is None:
            continue
        for family, target, replacement in _variants(node):
            start = _offset(text_lines, target.lineno, target.col_offset)
            end = _offset(text_lines, target.end_lineno, target.end_col_offset)
            original = source[start:end]
            new_text = ast.unparse(replacement)
            if new_text == original:
                continue
            mutated = source[:start] + new_text + source[end:]
            try:
                mutated_tree = ast.parse(mutated)
            except SyntaxError:
                continue
            equivalent = None
            if id(node) in docstrings:
                equivalent = "docstring"
            elif ast.dump(mutated_tree) == ast.dump(tree):
                equivalent = "identical AST"
            found.append(
                {
                    "path": path,
                    "line": node.lineno,
                    "col": node.col_offset,
                    "family": family,
                    "original": original,
                    "mutated": new_text,
                    "source": mutated,
                    "equivalent": equivalent,
                    "diff": "".join(
                        difflib.unified_diff(
                            source.splitlines(keepends=True),
                            mutated.splitlines(keepends=True),
                            f"a/{path}",
                            f"b/{path}",
                            n=1,
                        )
                    ),
                }
            )
    found.sort(key=lambda m: (m["path"], m["line"], m["col"], m["family"], m["mutated"]))
    for i, m in enumerate(found, 1):
        m["id"] = f"m{i:03d}"
    return found

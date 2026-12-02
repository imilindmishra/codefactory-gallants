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
STUB_FAMILIES = ("return_replacement", "statement_deletion")
BOUNDARY = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt}


def added_lines(patch: str, suffixes: tuple[str, ...] | None = (".py",)) -> dict[str, set[int]]:
    """Line numbers (in the patched file) of every line the patch adds, per file with one of
    suffixes (None: every file)."""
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
    return {p: lines for p, lines in added.items() if suffixes is None or p.endswith(suffixes)}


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


_EMPTY_BY_NAME = {
    "list": lambda: ast.List(elts=[]),
    "List": lambda: ast.List(elts=[]),
    "Sequence": lambda: ast.List(elts=[]),
    "Iterable": lambda: ast.List(elts=[]),
    "tuple": lambda: ast.Tuple(elts=[]),
    "Tuple": lambda: ast.Tuple(elts=[]),
    "dict": lambda: ast.Dict(keys=[], values=[]),
    "Dict": lambda: ast.Dict(keys=[], values=[]),
    "Mapping": lambda: ast.Dict(keys=[], values=[]),
    "set": lambda: ast.Call(func=ast.Name("set"), args=[], keywords=[]),
    "str": lambda: ast.Constant(""),
    "bytes": lambda: ast.Constant(b""),
    "int": lambda: ast.Constant(0),
    "float": lambda: ast.Constant(0.0),
    "bool": lambda: ast.Constant(False),
}


def _empty(node: ast.AST | None) -> ast.AST | None:
    """A trivial value of the type an annotation names or a literal has (`[]` for list[str],
    `""` for a string): what a stub of the same type returns. None when unknown or when the
    type already admits None (then `return None` is the type-correct stub)."""
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Attribute):
        node = ast.Name(node.attr)
    if isinstance(node, ast.Name) and node.id in _EMPTY_BY_NAME:
        return _EMPTY_BY_NAME[node.id]()
    if isinstance(node, ast.List | ast.ListComp):
        return ast.List(elts=[])
    if isinstance(node, ast.Tuple):
        return ast.Tuple(elts=[])
    if isinstance(node, ast.Dict | ast.DictComp):
        return ast.Dict(keys=[], values=[])
    if isinstance(node, ast.Constant) and node.value is not None:
        return _EMPTY_BY_NAME.get(type(node.value).__name__, lambda: None)()
    return None


def _unbinds_a_later_read(stmt: ast.AST, fn: ast.AST) -> bool:
    """Deleting `stmt` removes a binding of a local name the function reads after it: the
    feature then crashes (NameError) instead of returning a stub, so a test that only checks a
    type would be credited for catching a crash (M4 review 6: 1)."""
    bound = {
        n.id for n in ast.walk(stmt) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    }
    end = (stmt.end_lineno, stmt.end_col_offset)
    return any(
        isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in bound
        and (n.lineno, n.col_offset) > end
        for n in ast.walk(fn)
    )  # fmt: skip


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
    # Enclosing function of every node: its return annotation types the stub returns, and a
    # deleted statement outside any function (e.g. `name = property(...)`) does not stub the
    # feature, it removes the name.
    function_of: dict[int, ast.AST] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            for inner in ast.walk(fn):
                if inner is not fn:  # outer functions first: the innermost one wins
                    function_of[id(inner)] = fn
    found = []
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) not in lines or getattr(node, "end_lineno", None) is None:
            continue
        variants = _variants(node)
        typed = None
        if isinstance(node, ast.Return) and node.value is not None:
            fn = function_of.get(id(node))
            # A quoted annotation (`-> "list[str]"`) is a string, not a type: no typed stub
            # from it (M4 review 6, suspicion 1); the returned literal may still give one.
            returns = getattr(fn, "returns", None)
            annotated = None if isinstance(returns, ast.Constant) else _empty(returns)
            typed = annotated or _empty(node.value)
            if typed is not None:
                variants.append(("return_replacement", node, ast.Return(value=typed)))
        for family, target, replacement in variants:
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
            # Counts for "every NEW test function fails a stub": a return of a trivial value of
            # the right type (or None when no type is known), or a statement deleted inside a
            # function body; never deleting a definition at class or module level.
            if isinstance(node, ast.Return):
                is_none = isinstance(replacement, ast.Pass) or (
                    isinstance(getattr(replacement, "value", None), ast.Constant)
                    and replacement.value.value is None
                )
                stub = family in STUB_FAMILIES and (not is_none or typed is None)
            else:
                stub = (
                    family == "statement_deletion"
                    and id(node) in function_of
                    and not _unbinds_a_later_read(node, function_of[id(node)])
                )
            found.append(
                {
                    "stub": stub,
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

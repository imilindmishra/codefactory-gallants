"""Mine the repository at the base commit: a symbol map of its public API and a docs index.

Deterministic, no model. The proposer reads a compact rendering of both; the novelty gate
searches the documents.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from types import ModuleType

from factory import testrun

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    return f"({ast.unparse(node.args)})"


def _doc(node: ast.AST) -> str:
    text = ast.get_docstring(node) or ""
    return text.strip().splitlines()[0][:160] if text.strip() else ""


def _public(name: str) -> bool:
    return not name.startswith("_")


def symbols(
    files: dict[str, bytes],
    source_dir: str,
    package: str,
    *,
    adapter: ModuleType | None = None,
) -> list[dict]:
    """Public top-level functions and classes (with public methods) of every public module."""
    if hasattr(adapter, "symbols"):
        return adapter.symbols(files, source_dir, package)
    found = []
    prefix = source_dir.rstrip("/") + "/"
    for path in sorted(files):
        if not path.startswith(prefix) or not path.endswith(".py"):
            continue
        rel = path[len(prefix) : -3]
        parts = [p for p in rel.split("/") if p != "__init__"]
        if any(p.startswith("_") for p in parts):
            continue
        module = ".".join([package, *parts])
        tree = ast.parse(files[path].decode("utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and _public(node.name):
                found.append(
                    {
                        "name": f"{module}.{node.name}",
                        "kind": "function",
                        "signature": _signature(node),
                        "doc": _doc(node),
                    }
                )
            elif isinstance(node, ast.ClassDef) and _public(node.name):
                bases = [ast.unparse(b) for b in node.bases]
                found.append(
                    {
                        "name": f"{module}.{node.name}",
                        "kind": "class",
                        "bases": bases,
                        "doc": _doc(node),
                    }
                )
                for item in node.body:
                    if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and (
                        _public(item.name) or item.name == "__init__"
                    ):
                        found.append(
                            {
                                "name": f"{module}.{node.name}.{item.name}",
                                "kind": "method",
                                "signature": _signature(item),
                                "doc": _doc(item),
                            }
                        )
    return found


def docs_index(
    files: dict[str, bytes], doc_paths: tuple[str, ...], *, adapter: ModuleType | None = None
) -> list[dict]:
    """Every documentation file under doc_paths with its Markdown headings."""
    index = []
    suffixes = testrun.doc_suffixes(adapter)
    for path in sorted(files):
        if not any(path == d or path.startswith(d.rstrip("/") + "/") for d in doc_paths):
            continue
        if not path.endswith(suffixes) and "/" in path:
            continue
        text = files[path].decode("utf-8", errors="replace")
        headings = [m[2] for line in text.splitlines() if (m := _HEADING.match(line))]
        index.append({"path": path, "headings": headings, "bytes": len(files[path])})
    return index


def render_for_prompt(syms: list[dict], index: list[dict], limit: int = 60_000) -> str:
    """A compact text form of the symbol map and docs index for the proposer's prompt."""
    lines = ["## Public API (symbol, kind, signature, first docstring line)"]
    for s in syms:
        detail = s.get("signature", "(" + ", ".join(s.get("bases", [])) + ")")
        lines.append(f"- {s['name']} [{s['kind']}] {detail}  {s['doc']}".rstrip())
    lines.append("\n## Documentation (file: headings)")
    for d in index:
        lines.append(f"- {d['path']}: " + "; ".join(d["headings"][:25]))
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit] + "\n[truncated]"


def run(root: Path) -> int:
    from factory import environment

    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    tag, _ = environment.ensure_images(root)
    files = environment.export_files(
        tag, config["environment"]["workdir"], [adapter.SOURCE_DIR, *adapter.DOC_PATHS]
    )
    syms = symbols(files, adapter.SOURCE_DIR, adapter.PACKAGE, adapter=adapter)
    index = docs_index(files, adapter.DOC_PATHS, adapter=adapter)
    out = root / "reports" / "mine.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps(
            {"base_commit": config["repo"]["base_commit"], "symbols": syms, "docs": index}, indent=1
        )
        + "\n"
    )
    kinds = {k: sum(s["kind"] == k for s in syms) for k in ("function", "class", "method")}
    print(f"MINE: {len(syms)} symbols {kinds}, {len(index)} documents; wrote reports/mine.json")
    return 0

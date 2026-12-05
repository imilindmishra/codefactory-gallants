"""Spec writer: the `spec` agent turns a card into instruction.md; deterministic code checks it.

An instruction is accepted only if its requirements are bullets `- **R<n> (<TAG>).**` numbered
R1..Rn without gaps, every TAG is NEW, CHANGED or PRESERVED, at least one is NEW, and it holds
no code block longer than three lines (the instruction describes the API; it does not solve it).
"""

from __future__ import annotations

import ast
import re

from factory import prompts, testrun

TAGS = ("NEW", "CHANGED", "PRESERVED")
MAX_CODE_LINES = 3
_REQ = re.compile(r"^- \*\*R(\d+) \(([A-Z]+)\)\.\*\*\s*(.*)$")


def symbol_source(files: dict[str, str], name: str, source_dir: str, package: str) -> str:
    """Source text of a mined symbol (function, class or method), or "" if not found."""
    parts = name.split(".")
    if parts[0] != package:
        return ""
    for split in range(len(parts) - 1, 0, -1):
        module, inner = parts[1:split], parts[split:]
        for candidate in ("/".join(module) + ".py", "/".join([*module, "__init__"]) + ".py"):
            path = f"{source_dir.rstrip('/')}/{candidate}"
            if path not in files:
                continue
            text = files[path]
            nodes = ast.parse(text).body
            node = None
            for piece in inner:
                node = next((n for n in nodes if getattr(n, "name", None) == piece), None)
                if node is None:
                    break
                nodes = getattr(node, "body", [])
            if node is not None:
                return ast.get_source_segment(text, node) or ""
    return ""


def messages(config: dict, adapter, card: dict, files: dict[str, str], limit: int = 12_000):
    source_of = getattr(adapter, "symbol_source", symbol_source)
    fence = testrun.code_fence(adapter)
    chunks = []
    for name in card["touched_symbols"]:
        src = source_of(files, name, adapter.SOURCE_DIR, adapter.PACKAGE)
        if src:
            chunks.append(f"### {name}\n```{fence}\n{src}\n```")
    sources = "\n\n".join(chunks)
    if len(sources) > limit:
        sources = sources[:limit] + "\n[truncated]"
    template = prompts.path(adapter, "spec").read_text()
    prompt = template.format(
        package=adapter.PACKAGE,
        base_commit=config["repo"]["base_commit"],
        sources=sources or "(not found)",
        **{
            k: card[k]
            for k in (
                "title",
                "kind",
                "subsystem",
                "behaviour_today",
                "new_behaviour",
                "demo_command",
            )
        },
    )
    return [{"role": "user", "content": prompt}]


def strip_fence(text: str) -> str:
    """A reply wrapped whole in a ```markdown fence is unwrapped."""
    match = re.fullmatch(r"\s*```(?:markdown|md)?\n(.*)\n```\s*", text, re.S)
    return (match[1] if match else text).strip() + "\n"


def parse_requirements(text: str) -> list[dict]:
    """Each requirement with its tag, its text, and its line span [start, end)."""
    lines = text.splitlines()
    reqs, current = [], None
    for i, line in enumerate(lines):
        if match := _REQ.match(line):
            if current:
                reqs.append(current)
            current = {
                "id": f"R{match[1]}",
                "number": int(match[1]),
                "tag": match[2],
                "text": match[3].strip(),
                "start": i,
                "end": i + 1,
            }
        elif current and line.startswith((" ", "\t")) and line.strip():
            current["text"] += " " + line.strip()
            current["end"] = i + 1
        elif current:
            reqs.append(current)
            current = None
    if current:
        reqs.append(current)
    return reqs


def problems(text: str, reqs: list[dict]) -> list[str]:
    found = []
    if not reqs:
        found.append("no requirements in the form `- **R<n> (<TAG>).**`")
    numbers = [r["number"] for r in reqs]
    if numbers != list(range(1, len(reqs) + 1)):
        found.append(f"requirements are not numbered R1..R{len(reqs)} in order: {numbers}")
    bad = sorted({r["tag"] for r in reqs} - set(TAGS))
    if bad:
        found.append(f"unknown tags {bad}; use {list(TAGS)}")
    if reqs and not any(r["tag"] == "NEW" for r in reqs):
        found.append("no NEW requirement")
    empty = [r["id"] for r in reqs if not r["text"]]
    if empty:
        found.append(f"empty requirements: {empty}")
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        if len(block.strip().splitlines()) > MAX_CODE_LINES:
            found.append(f"code block longer than {MAX_CODE_LINES} lines")
            break
    if re.search(r"(?<![\w.])tests/", text):
        found.append("mentions files under tests/")
    return found


def write_spec(runner, config: dict, adapter, card: dict, files: dict[str, str]) -> dict:
    result = runner.run("spec", messages(config, adapter, card, files))
    instruction = strip_fence(result.text)
    reqs = parse_requirements(instruction)
    issues = problems(instruction, reqs)
    return {
        "card_id": card.get("id"),
        "cache_key": result.cache_key,
        "instruction": instruction,
        "requirements": [{k: r[k] for k in ("id", "tag", "text", "start", "end")} for r in reqs],
        "problems": issues,
        "ok": not issues,
    }

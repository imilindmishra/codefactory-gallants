"""LLM-written semantic mutants with two-model equivalence triage (plan 7.5a, 7.5b).

The AST mutator (G7) makes syntactic mutants; this asks a model (role `mutant`) for believable
semantic mistakes on the lines the reference patch adds. Each mutant edits one file of the
reference; one that does not apply, changes more or less than one file, or touches tests or the
test config is discarded with its reason.

Triage: a mutant whose AST equals the reference is equivalent with no model. Every other one is
shown, as a diff with the instruction, to two models (roles `triage_a` and `triage_b`,
configured on different models) when it is made; it is equivalent only when both say so, and a
disagreement or an unparsable answer keeps it a real mutant. `make` records all of this (and
each mutant's whole file) in <evidence>/semantic/, generate calls it, and G7 runs the recorded
mutants beside its AST ones (`load`, then `settle` applies a verdict to a survivor only), so
G7's score, its survivors and the hardening loop cover both; verify replays the record from the
cache (`replay_problems`). G7 hashes the record as an input, so changing it makes G7 stale.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import re
import shutil
from pathlib import Path

from factory import testrun

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
COUNT = 8
TRIAGE_ROLES = ("triage_a", "triage_b")
_HEADER = re.compile(r"^MUTANT:[ \t]*(.*)$", re.M)


def _sources(ref: dict[str, str], paths: list[str]) -> str:
    return "\n\n".join(f"### {p}\n```python\n{ref[p]}\n```" for p in paths)


def prompt(adapter, instruction: str, ref: dict[str, str], paths: list[str]) -> str:
    return (PROMPTS / "semantic_mutants.md").read_text().format(
        package=adapter.PACKAGE, count=COUNT, instruction=instruction,
        sources=_sources(ref, paths),
    )  # fmt: skip


def parse(text: str, adapter, ref: dict[str, str], paths: list[str]) -> tuple[list, list]:
    """(valid mutants [{id, path, line, source, description, original, mutated, diff,
    equivalent}], discarded) from a `mutant` reply. Deterministic, so verify can replay it."""
    from factory.stages import solve

    heads = list(_HEADER.finditer(text))
    protected = testrun.protected(adapter)
    found, discarded = [], []
    for i, head in enumerate(heads):
        body = text[head.end() : heads[i + 1].start() if i + 1 < len(heads) else None]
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
        removed = [ln[1:].strip() for ln in diff.splitlines()[2:] if ln.startswith("-")]
        added = [ln[1:].strip() for ln in diff.splitlines()[2:] if ln.startswith("+")]
        old, new = ref[path].splitlines(), source.splitlines()
        line = next((n + 1 for n, (a, b) in enumerate(zip(old, new, strict=False)) if a != b),
                    min(len(old), len(new)) + 1)  # fmt: skip
        found.append({
            "id": mid, "path": path, "line": line, "source": source, "description": desc,
            # What agent B is shown for a survivor (harden.py): the changed lines only.
            "original": " / ".join(removed), "mutated": " / ".join(added), "diff": diff,
            "family": "semantic", "equivalent": "identical AST" if tree_same else None,
        })  # fmt: skip
    return found, discarded


def triage_prompt(adapter, instruction: str, diff: str) -> str:
    return (
        (PROMPTS / "mutant_triage.md")
        .read_text()
        .format(package=adapter.PACKAGE, instruction=instruction, diff=diff)
    )


def verdict(text: str) -> dict:
    """One triage model's reply: equivalent is True, False or None (unparsable)."""
    try:
        data = json.loads(re.search(r"\{.*\}", text, re.S)[0])
    except (TypeError, json.JSONDecodeError):
        return {"equivalent": None, "reason": f"unparsable: {text[:200]}"}
    eq = data.get("equivalent")
    return {"equivalent": eq if isinstance(eq, bool) else None,
            "reason": str(data.get("reason", ""))[:500]}  # fmt: skip


def triage(runner, adapter, instruction: str, mutant: dict) -> dict:
    """Two models' verdicts on one mutant; equivalent only if both say true."""
    text = triage_prompt(adapter, instruction, mutant["diff"])
    verdicts, keys = {}, {}
    for role in TRIAGE_ROLES:
        reply = runner.run(role, [{"role": "user", "content": text}])
        verdicts[role], keys[role] = verdict(reply.text), reply.cache_key
    both = all(v["equivalent"] is True for v in verdicts.values())
    return {"equivalent": both, "verdicts": verdicts, "cache_keys": keys}


def reference(task: Path, base: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """The reference-patched files and the source files its patch adds lines to."""
    from factory.gates import mutator
    from factory.stages import wrong

    patch = (task / "solution" / "solution.patch").read_text()
    ref = wrong.patched_files(base, patch)
    return ref, sorted(p for p in mutator.added_lines(patch) if p in ref and p.endswith(".py"))


def make(runner, adapter, task: Path, base: dict[str, str], out_dir: Path) -> dict:
    """Ask for mutants, triage each (both models, before it is run: G7 applies a verdict only
    to a mutant that survives), and write out_dir/semantic.json plus each mutant's whole file
    (<id>.py) with its SHA-256."""
    from factory.evidence import provenance

    instruction = (task / "instruction.md").read_text()
    ref, paths = reference(task, base)
    reply = runner.run("mutant", [{"role": "user", "content": prompt(adapter, instruction, ref,
                                                                     paths)}])  # fmt: skip
    found, discarded = parse(reply.text, adapter, ref, paths)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    recorded = []
    for m in found:
        source = m.pop("source")
        (out_dir / f"{m['id']}.py").write_text(source)
        m |= {"source_file": f"{m['id']}.py",
              "source_sha256": hashlib.sha256(source.encode()).hexdigest()}  # fmt: skip
        if not m["equivalent"]:
            m["triage"] = triage(runner, adapter, instruction, m)
        recorded.append(m)
    record = {
        "runner": getattr(runner, "kind", "live"),
        "cache_key": reply.cache_key,
        "mutants": recorded,
        "discarded": discarded,
        "provenance": provenance.provenance(task),
    }
    (out_dir / "semantic.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return record


def inputs(out_dir: Path) -> list[str]:
    """Evidence files G7's verdict depends on, relative to the evidence dir: semantic.json
    (hashed even when missing, so adding one later makes an AST-only G7 stale) and each file."""
    files = ["semantic/semantic.json"]
    record = out_dir / "semantic.json"
    if record.is_file():
        files += [f"semantic/{m['source_file']}" for m in json.loads(record.read_text())["mutants"]]
    return files


def load(out_dir: Path) -> list[dict]:
    """The recorded mutants with their files, ready for mutation.run_mutants; [] when none.
    A file that is not the one recorded is an error, never a silent skip."""
    record = out_dir / "semantic.json"
    if not record.is_file():
        return []
    found = []
    for m in json.loads(record.read_text())["mutants"]:
        source = (out_dir / m["source_file"]).read_text()
        if hashlib.sha256(source.encode()).hexdigest() != m["source_sha256"]:
            raise RuntimeError(f"semantic mutant {m['id']} is not the file its run recorded")
        found.append({k: v for k, v in m.items() if k not in ("source_file", "source_sha256")}
                     | {"source": source, "stub": False})  # fmt: skip
    return found


def settle(mutants: list[dict]) -> None:
    """After running: a semantic survivor both triage models called equivalent is equivalent.
    A killed mutant's verdict is not used."""
    for m in mutants:
        if m.get("family") == "semantic" and not m["killed"] and not m["equivalent"]:
            if (m.get("triage") or {}).get("equivalent"):
                m["equivalent"] = "both triage models"


def run(runner, adapter, task: Path, base: dict[str, str], out_dir: Path, execute) -> dict:
    """Standalone: make, then execute(found) (mutation.run_mutants), then settle."""
    record = make(runner, adapter, task, base, out_dir)
    found = load(out_dir)
    result = execute(found) if found else {"baseline": {}, "mutants": []}
    settle(result["mutants"])
    return result | {"discarded": record["discarded"]}


def judge(result: dict) -> dict:
    """G7's verdict over the semantic mutants alone (the stub check is G7's own)."""
    from factory.gates import mutation

    gate = mutation.judge(result, functions={})
    del gate["checks"]["every_new_test_function_fails_a_stub"]
    gate["pass"] = all(c["pass"] for c in gate["checks"].values())
    return gate | {"gate": "G7_semantic", "discarded": result.get("discarded", [])}


def replay_problems(record: dict, entries: dict[str, dict | None], adapter, task: Path,
                    base: dict[str, str], out_dir: Path) -> list[str]:  # fmt: skip
    """verify: semantic.json must be what its cached replies make. entries: cache key -> cache
    entry (None when missing). The mutant reply, parsed again, gives the same files (their
    SHA-256), and each recorded triage verdict is what its cached reply says."""
    problems = []
    entry = entries.get(record.get("cache_key"))
    if not entry or entry.get("role") != "mutant":
        return ["its mutant reply is not in the cache"]
    ref, paths = reference(task, base)
    found, _ = parse(entry.get("text", ""), adapter, ref, paths)
    rebuilt = {m["id"]: hashlib.sha256(m["source"].encode()).hexdigest() for m in found}
    recorded = {m["id"]: m["source_sha256"] for m in record["mutants"]}
    if rebuilt != recorded:
        problems.append("its mutants differ from what the cached mutant reply makes")
    for m in record["mutants"]:
        path = out_dir / m["source_file"]
        if (
            not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != m["source_sha256"]
        ):
            problems.append(f"{m['source_file']} is not the file its run recorded")
        for role, key in ((m.get("triage") or {}).get("cache_keys") or {}).items():
            e = entries.get(key)
            if not e or e.get("role") != role:
                problems.append(f"{m['id']} {role} verdict is not in the cache")
            elif verdict(e.get("text", "")) != m["triage"]["verdicts"][role]:
                problems.append(f"{m['id']} {role} verdict differs from its cached reply")
        if not m["equivalent"] and "triage" not in m:
            problems.append(f"{m['id']} was never triaged")
    return problems

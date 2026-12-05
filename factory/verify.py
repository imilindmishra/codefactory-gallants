"""`make verify` (PROMPT.md 4, 5.3): re-run G1-G7 and the selection on the shipped packages with
no API keys (G8-G12, G10's static exploit suite included, are not re-run), replaying wrong
implementations from their saved patches and mutants from the reference patch, and print one line:
`FACTORY_VERIFY: PASS tasks=N min_level=Lk` or `FACTORY_VERIFY: FAIL <reasons>`.

Gate evidence is written to a scratch copy of the evidence directory, so verifying never changes
the tree. A run's recorded LLM cache entries (`cache_used.json`, 4.28) must each be committed
with the recorded SHA-256.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path

from factory import testrun

GATES = ["G1", "G2", "G3", "G4", "G5", "G6", "G7"]


def _no_api_keys(config: dict) -> None:
    """Verification may not depend on a model: every provider's key variable is removed and
    the runner may only replay."""
    # The well-known names too: a provider dropped from factory.toml may still have its key set.
    names = {"OPENAI_API_KEY", "ANTHROPIC_API_KEY"} | {
        p["api_key_env"] for p in config.get("providers", {}).values() if p.get("api_key_env")
    }
    for key in names:
        os.environ.pop(key, None)
    os.environ["FACTORY_REPLAY"] = "1"


def cache_problems(root: Path, reports_dir: Path) -> list[str]:
    """Each recorded cache entry must be committed, with the recorded content."""
    problems = []
    for record in sorted(reports_dir.rglob("cache_used.json")):
        for rel, sha in json.loads(record.read_text()).items():
            tracked = (
                subprocess.run(
                    ["git", "-C", str(root), "ls-files", "--error-unmatch", rel],
                    capture_output=True,
                ).returncode
                == 0
            )
            path = root / rel
            if not tracked:
                problems.append(f"cache entry {rel} is not committed")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != sha:
                problems.append(f"cache entry {rel} differs from the run that used it")
    return problems


def selection(root: Path, tasks: list[Path], evidence: Path, k: int, config: dict) -> dict:
    from factory import environment
    from factory.stages import select

    adapter = environment.load_adapter(config)
    image, _ = environment.ensure_images(root)
    raw = environment.export_files(image, config["environment"]["workdir"], [adapter.SOURCE_DIR])
    base = {key: value.decode("utf-8", "replace") for key, value in raw.items()}
    min_distance = config.get("select", {}).get("min_jaccard_distance", 0.5)
    return select.run(tasks, base, evidence, k=k, min_distance=min_distance, adapter=adapter)


FACTORY_MADE = ("live", "replay")


def _git(root: Path, *args: str) -> str:
    p = subprocess.run(
        ["git", "-c", f"safe.directory={root}", "-C", str(root), *args],
        capture_output=True,
        text=True,
        errors="replace",
    )
    return p.stdout if p.returncode == 0 else ""


def base_files(root: Path, config: dict) -> dict[str, str]:
    """The files at the base commit that generate gave wrong.make (7.11), from the image."""
    from factory import environment
    from factory.stages.generate import generation_paths

    adapter = environment.load_adapter(config)
    image, _ = environment.ensure_images(root)
    raw = environment.export_files(
        image, config["environment"]["workdir"], generation_paths(adapter)
    )
    return {key: value.decode("utf-8", "replace") for key, value in raw.items()}


def replay_problem(
    entry: dict, saved_patch: str, solution_patch: str, base: dict[str, str], adapter
) -> str | None:
    """Rebuild a wrong implementation from its cached reply (edits applied to the reference
    files, as `wrong.make` does) and compare it, file by file, with what the saved patch makes
    of the base files. None when they are the same."""
    from factory.stages import solve, wrong

    if entry.get("role") != "wrong_impl":
        return f"its cache entry is a {entry.get('role')!r} reply, not wrong_impl"
    try:
        ref = wrong.patched_files(base, solution_patch)
        protected = testrun.protected(adapter)
        changed = solve.apply_edits(
            {**base, **ref},
            solve.parse_edits(entry.get("text", "")),
            adapter.TESTS_DIR,
            protected,
            (adapter.TEST_CONFIG,),
        )
        rebuilt = {**ref, **changed}
        saved = wrong.patched_files(base, saved_patch)
    except Exception as exc:  # an unparsable reply or a patch that does not apply
        return f"cannot be rebuilt from its cached reply ({type(exc).__name__})"
    differing = sorted(
        p
        for p in set(saved) | set(rebuilt)
        if saved.get(p, base.get(p)) != rebuilt.get(p, base.get(p))
    )
    return f"differs from its cached reply in {differing}" if differing else None


def semantic_problems(
    root: Path, task: Path, evidence_root: Path, used: dict, base: dict[str, str], adapter
) -> list[str]:
    """7.5b: the task's semantic mutants and triage verdicts are what their cached replies make,
    and every reply they came from is in the run's cache record."""
    from factory.gates import semantic

    out_dir = evidence_root / task.name / "semantic"
    if not (out_dir / "semantic.json").exists():
        if not getattr(adapter, "SEMANTIC_MUTANTS", True):
            return []
        return [f"{task.name} has no semantic/semantic.json"]
    record = json.loads((out_dir / "semantic.json").read_text())
    if record.get("runner") not in FACTORY_MADE:
        return [f"{task.name} semantic mutants were made by {record.get('runner')!r}"]
    keys = [record.get("cache_key")] + [
        k
        for m in record.get("mutants", [])
        for k in (m.get("triage") or {}).get("cache_keys", {}).values()
    ]
    entries, problems = {}, []
    for key in keys:
        rel = f"cache/llm/{key}.json"
        entries[key] = (
            json.loads((root / rel).read_text()) if key and (root / rel).exists() else None
        )
        if entries[key] is not None and rel not in used:
            problems.append(f"{task.name} semantic reply {rel} is not in cache_used.json")
    why = semantic.replay_problems(record, entries, adapter, task, base, out_dir)
    return problems + [f"{task.name} semantic: {w}" for w in why]


def origin_problems(
    root: Path,
    tasks: list[Path],
    tasks_dir: Path,
    evidence_root: Path,
    reports_dir: Path,
    base: dict[str, str],
    adapter,
) -> list[str]:
    """Only committed factory output counts (M5 review 3): the packages and their evidence are
    committed and unchanged, each package was made by a live or replayed model run, each wrong
    patch is the one its run recorded from a cached reply, and the run's cache record exists."""
    problems = []
    record_path = reports_dir / "cache_used.json"
    used = json.loads(record_path.read_text()) if record_path.exists() else {}
    for where in (tasks_dir, evidence_root, record_path):
        rel = where.relative_to(root) if where.is_relative_to(root) else where
        if not _git(root, "ls-files", "--", str(rel)).strip():
            problems.append(f"{rel} is not committed")
        elif _git(root, "status", "--porcelain", "--untracked-files=all", "--", str(rel)).strip():
            problems.append(f"{rel} has uncommitted changes")
    for task in tasks:
        meta = tomllib.loads((task / "task.toml").read_text()).get("metadata", {})
        if meta.get("generated_by") not in FACTORY_MADE:
            problems.append(
                f"{task.name} was made by {meta.get('generated_by')!r}, not a model run"
            )
        record = evidence_root / task.name / "wrong" / "wrong.json"
        if not record.exists():
            problems.append(f"{task.name} has no wrong.json")
            continue
        wrong = json.loads(record.read_text())
        if wrong.get("runner") not in FACTORY_MADE:
            problems.append(f"{task.name} wrong patches were made by {wrong.get('runner')!r}")
        solution_path = task / "solution" / "solution.patch"
        if not solution_path.exists():
            problems.append(f"{task.name} has no solution/solution.patch")
            continue
        solution = solution_path.read_text()
        problems += semantic_problems(root, task, evidence_root, used, base, adapter)
        for rid, res in wrong.get("results", {}).items():
            if not res.get("ok"):
                continue
            patch = record.parent / res["patch_file"]
            sha = hashlib.sha256(patch.read_bytes()).hexdigest() if patch.exists() else None
            if sha != res.get("patch_sha256"):
                problems.append(f"{task.name} {rid}.patch is not the patch its run recorded")
            key = (res.get("attempts") or [{}])[-1].get("cache_key")
            entry_rel = f"cache/llm/{key}.json"
            if not key or not (root / entry_rel).exists():
                problems.append(f"{task.name} {rid}.patch has no cached wrong_impl reply")
                continue
            if entry_rel not in used:
                problems.append(
                    f"{task.name} {rid}.patch reply {entry_rel} is not in cache_used.json"
                )
            # The patch must be what the cached reply makes, not merely sit beside it (5.5).
            why = replay_problem(
                json.loads((root / entry_rel).read_text()),
                patch.read_text() if patch.exists() else "",
                solution,
                base,
                adapter,
            )
            if why:
                problems.append(f"{task.name} {rid}.patch {why}")
    return problems


def run(
    root: Path,
    tasks_dir: Path,
    evidence_root: Path,
    expect: int,
    reports_dir: Path | None = None,
) -> tuple[bool, str]:
    from factory import environment
    from factory.evidence import provenance
    from factory.gates import core, levels

    config = environment.load_config(root)
    _no_api_keys(config)
    reasons: list[str] = []
    if problem := provenance.evidence_problem(provenance.factory_identity()):
        return False, f"FACTORY_VERIFY: FAIL {problem}"
    tasks = sorted(p for p in tasks_dir.glob("*") if (p / "task.toml").is_file())
    if len(tasks) != expect:
        reasons.append(f"found {len(tasks)} tasks in {tasks_dir}, expected {expect}")
    # Cheap and decisive: no gate runs on output the factory did not commit.
    if origin := origin_problems(
        root,
        tasks,
        tasks_dir,
        evidence_root,
        reports_dir or root / "reports",
        base_files(root, config) if tasks else {},
        environment.load_adapter(config),
    ):
        return False, "FACTORY_VERIFY: FAIL " + "; ".join(reasons + origin)
    found_levels: list[int] = []
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "evidence"
        if evidence_root.is_dir():
            shutil.copytree(evidence_root, scratch)
        scratch.mkdir(exist_ok=True)
        for task in tasks:
            results, _ = core.validate(root, task, GATES, scratch)
            cert = levels.certify(task, scratch / task.name)
            failed = [r["gate"] for r in results if not r["pass"]]
            found_levels.append(int(cert["level"][1:]) if cert["level"] else -1)
            if not cert["ships"]:
                reasons.append(f"{task.name} level {cert['level']} (failed {','.join(failed)})")
        # Only a selection ships (M5 review 1): every shipped package must be selected, and
        # together they must make a full selection of `expect` independent tasks.
        if tasks and not reasons:
            chosen = selection(root, tasks, scratch, expect, config)
            unselected = [t.name for t in tasks if t.name not in chosen["selected"]]
            for name in unselected:
                why = "; ".join(chosen["rejected"].get(name, ["not selected"]))
                reasons.append(f"{name} is not selected ({why})")
            if not chosen["enough"] and not unselected:
                reasons.append(f"selection has {len(chosen['selected'])} of {expect} tasks")
    reasons += cache_problems(root, root / "reports")
    min_level = min(found_levels) if found_levels else None
    if reasons:
        return False, "FACTORY_VERIFY: FAIL " + "; ".join(reasons)
    return True, f"FACTORY_VERIFY: PASS tasks={len(tasks)} min_level=L{min_level}"

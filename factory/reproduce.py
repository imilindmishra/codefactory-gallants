"""`make reproduce` (PROMPT.md 4, 6.1): rebuild the shipped packages from the LLM cache and
compare them byte for byte (tree SHA-256) with what ships in the tasks dir.

The rebuild is a full `generate` run with a replay-only runner (no network; a cache miss stops
it), written to a scratch dir under build/ so the shipped output is never touched. A scripted
runner can stand in for the cache (`--scripted`) to show that the pipeline itself is
deterministic; such a run proves nothing about the cache.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path


def tree_hashes(tasks_dir: Path) -> dict[str, str]:
    from factory.evidence import provenance

    if not tasks_dir.is_dir():
        return {}
    return {
        p.name: provenance.tree_sha256(p)
        for p in sorted(tasks_dir.iterdir())
        if (p / "task.toml").is_file()
    }


def compare(shipped: dict[str, str], rebuilt: dict[str, str]) -> list[str]:
    """Differences between the shipped and the rebuilt packages, by name and tree hash."""
    problems = [f"{n} was not rebuilt" for n in sorted(set(shipped) - set(rebuilt))]
    problems += [f"{n} was rebuilt but does not ship" for n in sorted(set(rebuilt) - set(shipped))]
    problems += [
        f"{n} differs (shipped {shipped[n][:12]}, rebuilt {rebuilt[n][:12]})"
        for n in sorted(set(shipped) & set(rebuilt))
        if shipped[n] != rebuilt[n]
    ]
    return problems


def run(root: Path, tasks_dir: Path, scratch: Path, runner) -> tuple[bool, str, dict]:
    from factory import environment
    from factory.stages import generate

    config = environment.load_config(root)
    shipped = tree_hashes(tasks_dir)
    if not shipped:
        return False, f"REPRODUCE: FAIL nothing ships in {tasks_dir}", {}
    shutil.rmtree(scratch, ignore_errors=True)
    result = generate.generate(
        root,
        runner,
        tasks=len(shipped),
        out_dir=scratch / "tasks",
        evidence_dir=scratch / "evidence",
        reports_dir=scratch / "reports",
    )
    rebuilt = tree_hashes(scratch / "tasks")
    problems = compare(shipped, rebuilt)
    detail = {
        "runner": getattr(runner, "kind", "replay"),
        "shipped": shipped,
        "rebuilt": rebuilt,
        "problems": problems,
        "funnel": result["funnel"],
        "select_tasks": config.get("select", {}).get("tasks"),
    }
    (scratch / "reproduce.json").write_text(json.dumps(detail, indent=1) + "\n")
    if problems:
        return False, "REPRODUCE: FAIL " + "; ".join(problems), detail
    return True, f"REPRODUCE: OK {len(shipped)} packages identical ({detail['runner']})", detail

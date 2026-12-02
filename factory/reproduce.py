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


def content_sha256(task: Path) -> str:
    """The package's tree hash with task.toml's `generated_by` line left out: that line names the
    runner (a live run writes `live`, its cache replay `replay`) and nothing else, so a replayed
    rebuild of a live package must still match (M6 review 1). Every other byte counts."""
    import hashlib

    digest = hashlib.sha256()
    for path in sorted(p for p in task.rglob("*") if p.is_file()):
        rel = path.relative_to(task).as_posix()
        data = path.read_bytes()
        if rel == "task.toml":
            data = b"".join(
                line
                for line in data.splitlines(keepends=True)
                if not line.startswith(b"generated_by = ")
            )
        executable = "x" if path.stat().st_mode & 0o111 else "-"
        digest.update(f"{rel}\0{executable}\0".encode())
        digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest()


def tree_hashes(tasks_dir: Path) -> dict[str, str]:
    if not tasks_dir.is_dir():
        return {}
    return {
        p.name: content_sha256(p)
        for p in sorted(tasks_dir.iterdir())
        if (p / "task.toml").is_file()
    }


def safe_scratch(root: Path, scratch: Path) -> Path:
    """The scratch dir is deleted first: it must resolve strictly inside root/build."""
    build = (root / "build").resolve()
    target = (root / scratch).resolve()
    if target == build or not target.is_relative_to(build):
        raise ValueError(
            f"--scratch must be a directory inside build/ (it is deleted), not {scratch}"
        )
    return target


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


def run(
    root: Path, tasks_dir: Path, scratch: Path, runner, reports_dir: Path | None = None
) -> tuple[bool, str, dict]:
    from factory import environment
    from factory.stages import generate

    config = environment.load_config(root)
    shipped = tree_hashes(tasks_dir)
    if not shipped:
        return False, f"REPRODUCE: FAIL nothing ships in {tasks_dir}", {}
    scratch = safe_scratch(root, scratch)
    # The same request as the shipped run: its selection records how many tasks it asked for.
    selection = (reports_dir or root / "reports") / "selection.json"
    asked = json.loads(selection.read_text()).get("k") if selection.exists() else None
    shutil.rmtree(scratch, ignore_errors=True)
    result = generate.generate(
        root,
        runner,
        tasks=asked or len(shipped),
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

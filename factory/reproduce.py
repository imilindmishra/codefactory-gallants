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

from factory.agents.runner import CacheMiss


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


def safe_scratch(root: Path, scratch: Path, tasks_dir: Path | None = None) -> Path:
    """The scratch dir is deleted first: it must resolve strictly inside root/build, and never
    be (or contain) the tasks dir being reproduced (M6 review 2: 1)."""
    if (root / "build").is_symlink():
        # A symlinked build/ resolves outside the repo: deleting "inside build/" would delete
        # wherever it points (M6 review 2, suspicion 2).
        raise ValueError("build/ is a symlink; the scratch dir it would delete is outside the repo")
    build = (root / "build").resolve()
    target = (root / scratch).resolve()
    if target == build or not target.is_relative_to(build):
        raise ValueError(
            f"--scratch must be a directory inside build/ (it is deleted), not {scratch}"
        )
    if tasks_dir is not None and (root / tasks_dir).resolve().is_relative_to(target):
        raise ValueError(f"--scratch {scratch} contains the tasks dir {tasks_dir}; it is deleted")
    return target


def selection_file(root: Path, tasks_dir: Path, reports_dir: Path | None = None) -> Path:
    """The selection.json of the run being reproduced: --reports-dir, else reports/ next to
    its tasks dir (the default output/tasks run writes to the root reports/). Missing is an
    error, never a fallback to another run's selection (M6 review 2, suspicion 3)."""
    if reports_dir is not None:
        path = reports_dir / "selection.json"
    elif (root / tasks_dir).resolve() == (root / "output" / "tasks").resolve():
        path = root / "reports" / "selection.json"
    else:
        path = (root / tasks_dir).parent / "reports" / "selection.json"
    if not path.is_file():
        raise ValueError(f"no selection.json for {tasks_dir} at {path}; pass --reports-dir")
    return path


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


def budget_stop_problems(shipped_reports: Path, replay_reports: Path, exc: Exception) -> list:
    """[] when the shipped run stopped at its budget and the replay, ending in `exc` (a cache
    miss), used the same cache entries and made the same funnel; else what differs."""

    def read(d: Path, name: str):
        f = d / name
        return json.loads(f.read_text()) if f.is_file() else None

    live = read(shipped_reports, "funnel.json") or {}
    if not str(live.get("aborted", "")).startswith("BudgetExceeded"):
        return [f"CacheMiss: {exc}"]
    problems = []
    if read(shipped_reports, "cache_used.json") != read(replay_reports, "cache_used.json"):
        problems.append(f"CacheMiss: {exc}; the replay did not use the shipped run's replies")
    replay = read(replay_reports, "funnel.json") or {}
    if any(live.get(k) != replay.get(k) for k in ("passed", "rejected", "repair_rounds")):
        problems.append("the replay's funnel is not the shipped run's")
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
    try:
        scratch = safe_scratch(root, scratch, tasks_dir)
        selection = selection_file(root, tasks_dir, reports_dir)
    except ValueError as exc:
        return False, f"REPRODUCE: FAIL {exc}", {}
    # The same request as the shipped run: its selection records how many tasks it asked for.
    asked = json.loads(selection.read_text()).get("k")
    if not isinstance(asked, int) or asked < 1:
        return False, f"REPRODUCE: FAIL {selection} records no task count (k)", {}
    shutil.rmtree(scratch, ignore_errors=True)
    try:
        result = generate.generate(
            root,
            runner,
            tasks=asked,
            out_dir=scratch / "tasks",
            evidence_dir=scratch / "evidence",
            reports_dir=scratch / "reports",
        )
        stopped = []
    except CacheMiss as exc:
        # A run the budget stopped made no reply for its last call, so its replay ends there
        # with a cache miss. That is the same run only if it used exactly the replies the
        # shipped run used and its funnel is the shipped one; anything else is a failure.
        stopped = budget_stop_problems(selection.parent, scratch / "reports", exc)
        result = {"funnel": json.loads((scratch / "reports" / "funnel.json").read_text())}
    rebuilt = tree_hashes(scratch / "tasks")
    problems = stopped + compare(shipped, rebuilt)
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

"""Run Harbor and read what it produced. Nothing here trusts Harbor's exit code."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def harbor_exe() -> str:
    beside = Path(sys.executable).parent / "harbor"
    return str(beside) if beside.exists() else "harbor"


def lint(task_dir: Path, ignore: tuple[str, ...] = ()) -> list[str]:
    """Sorted rule names `harbor lint` reports for the task."""
    cmd = [harbor_exe(), "lint", str(task_dir), "--json"]
    for rule in ignore:
        cmd += ["--ignore", rule]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    try:
        findings = json.loads(p.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"harbor lint gave no JSON (exit {p.returncode}): {p.stderr}") from exc
    return sorted({f["rule"] for f in findings})


def read_trial(job_dir: Path) -> dict:
    """Summarise the single trial under a jobs dir written by `harbor run -o`.

    reward is None when the verifier produced none (the environment crashed).
    """
    results = [p for p in job_dir.glob("*/*/result.json")]
    if len(results) != 1:
        return {"reward": None, "exception": f"expected 1 trial, found {len(results)}", "dir": None}
    data = json.loads(results[0].read_text())
    exc = data.get("exception_info")
    rewards = (data.get("verifier_result") or {}).get("rewards") or {}
    return {
        "reward": rewards.get("reward"),
        "exception": exc["exception_type"] if exc else None,
        "cost_usd": (data.get("agent_result") or {}).get("cost_usd"),
        "dir": str(results[0].parent),
    }


def run_trial(
    task_dir: Path, agent: str, job_dir: Path, model: str | None = None, extra: tuple[str, ...] = ()
) -> dict:
    """The guide's validation command, verbatim, then read_trial plus the exit code."""
    cmd = [harbor_exe(), "run", "-p", str(task_dir), "-a", agent, "-k", "1"]
    cmd += ["-m", model] if model else []
    cmd += [*extra, "-o", str(job_dir), "--no-delete", "-y"]
    try:
        code = subprocess.run(cmd, capture_output=True, text=True, timeout=3 * 3600).returncode
    except subprocess.TimeoutExpired:
        code = None
    trial = read_trial(job_dir)
    trial["exit_code"] = code
    if code is None:
        trial |= {"reward": None, "exception": "TimeoutExpired"}
    if trial["dir"]:
        # --no-delete keeps the trial's images (agent, and verifier in separate mode); remove
        # them so runs do not pile up.
        name = Path(trial["dir"]).name.lower()
        images = [f"{name}__env-main", f"{name}__verifier__trial-main"]
        subprocess.run(["docker", "image", "rm", "-f", *images], capture_output=True)
    return trial

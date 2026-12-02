"""G12 (PROMPT.md 5): the `harbor check` rubric report on a package. Advisory: it never changes
the level (levels.py) and is never the sole reason to accept or reject a task.

`harbor check` runs an agent (configured in [g12], default claude-code on a Sonnet model) over
the task against Harbor's built-in rubric; each criterion comes back pass, fail or
not_applicable with an explanation. The report's cost is added to reports/cost.jsonl so the
factory budget counts it, and a run with no budget left is refused before it starts.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path


def run(task: Path, agent: str, model: str, setup_multiplier: float = 1.0) -> dict:
    """{"results": [...], "error": str | None} from `harbor check`. setup_multiplier scales
    Harbor's 360 s agent-setup limit (installing the agent in its image can take longer)."""
    from factory import harbor

    with tempfile.TemporaryDirectory() as tmp:
        job_config = Path(tmp) / "job.json"
        job_config.write_text(json.dumps({"agent_setup_timeout_multiplier": setup_multiplier}))
        cmd = [harbor.harbor_exe(), "check", str(task), "-a", agent, "-m", model,
               "-o", tmp, "--job-name", "g12", "-c", str(job_config), "-q"]  # fmt: skip
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        report = Path(tmp) / "g12" / "check_report.json"
        if not report.exists():
            tail = (p.stderr or p.stdout)[-1500:]
            return {"results": [], "error": f"no check_report.json (exit {p.returncode}): {tail}"}
        return json.loads(report.read_text()) | {"error": None}


def judge(report: dict) -> dict:
    """Pass when the check produced a result and no criterion failed."""

    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    results = report.get("results") or []
    errors = [r["error"] for r in results if r.get("error")] + (
        [report["error"]] if report.get("error") else []
    )
    checks = {"check_ran": check(bool(results) and not errors, errors or len(results))}
    for r in results:
        for name, c in (r.get("checks") or {}).items():
            checks[name] = check(c["outcome"] != "fail", f"{c['outcome']}: {c['explanation']}")
    cost = sum(r.get("cost_usd") or 0.0 for r in results)
    return {
        "gate": "G12",
        "advisory": True,
        "pass": all(c["pass"] for c in checks.values()),
        "checks": checks,
        "cost_usd": cost,
    }


def log_cost(root: Path, model: str, cost: float) -> None:
    """Into the factory's cost log, in the runner's line format, so the budget counts it."""
    log = root / "reports" / "cost.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    line = {"role": "g12", "provider": "harbor check", "model": model, "label": "harbor check",
            "cost_usd": cost, "usage": {}, "cache_key": None}  # fmt: skip
    with log.open("a") as f:
        f.write(json.dumps(line, sort_keys=True) + "\n")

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
        data = json.loads(report.read_text())
        trials = sorted((Path(tmp) / "g12").glob("*/result.json"))
        data["results"] = [
            recover(r, trials[0].parent) if r.get("error") and len(trials) == 1 else r
            for r in data.get("results", [])
        ]
        return data | {"error": None}


def recover(result: dict, trial: Path) -> dict:
    """Harbor 0.25.0's check sometimes never runs its own verifier (it downloads
    /logs/verifier without uploading or running test.sh: DownloadVerifierDirError), so a
    finished review is reported as an error. When the agent's check-result.json came back as an
    artifact, it is validated here against the rubric Harbor used (every criterion once, a valid
    outcome, an explanation) and used, marked `recovered`; otherwise the error stands. The
    trial's own cost is taken either way, since Harbor's report drops it on error."""
    from harbor.cli.quality_checker.models import CheckOutcome, load_rubric

    trial_result = json.loads((trial / "result.json").read_text())
    cost = (trial_result.get("agent_result") or {}).get("cost_usd")
    out = result | {"cost_usd": cost}
    artifact = trial / "artifacts" / "check-result.json"
    if not artifact.is_file():
        return out
    try:
        checks = json.loads(artifact.read_text())
        names = {c.name for c in load_rubric().criteria}
        outcomes = {o.value for o in CheckOutcome}
        valid = (
            isinstance(checks, dict)
            and set(checks) == names
            and all(
                isinstance(c, dict) and c.get("outcome") in outcomes
                and isinstance(c.get("explanation"), str) and c["explanation"].strip()
                for c in checks.values()
            )
        )  # fmt: skip
    except json.JSONDecodeError:
        valid = False
    if not valid:
        return out | {"error": result["error"] + " (and check-result.json is not valid)"}
    return out | {"checks": checks, "error": None, "recovered": result["error"][:300]}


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


def log_cost(
    root: Path, model: str, cost: float, role: str = "g12", label: str = "harbor check"
) -> None:
    """Into the factory's cost log, in the runner's line format, so the budget counts it."""
    log = root / "reports" / "cost.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    line = {"role": role, "provider": label, "model": model, "label": label,
            "cost_usd": cost, "usage": {}, "cache_key": None, "source": "advisory"}  # fmt: skip
    with log.open("a") as f:
        f.write(json.dumps(line, sort_keys=True) + "\n")

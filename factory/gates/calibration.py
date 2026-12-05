"""G11 calibration badge (PROMPT.md 5): at least two real agents, three attempts each, through
Harbor; pass@1 and pass@k per agent; a task every agent solves or none solves is flagged.

Each attempt is its own `harbor run -k 1` (factory.harbor.run_trial), so every reward is read
from that trial's result.json, never from Harbor's exit code. A trial with no reward (the
environment crashed) is an error, not a failure: the badge needs every attempt graded.
`nop` and `oracle` are Harbor's baselines, not agents; they may run (they prove the plumbing)
but never count toward the two real agents.
"""

from __future__ import annotations

import tempfile
from math import comb
from pathlib import Path

MIN_AGENTS, MIN_ATTEMPTS = 2, 3
BASELINES = ("nop", "oracle")


def pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased pass@k from n attempts with c successes (Chen et al. 2021)."""
    if n - c < k:
        return 1.0
    return 1.0 - comb(n - c, k) / comb(n, k)


def parse_agent(spec: str) -> dict:
    """`name` or `name:model` (the model may itself contain colons or slashes)."""
    name, _, model = spec.partition(":")
    return {"name": name, "model": model or None}


def run(task: Path, agents: list[str], attempts: int, trial=None) -> dict:
    from factory import harbor

    trial = trial or harbor.run_trial
    out = {}
    for spec in agents:
        agent = parse_agent(spec)
        trials = []
        for i in range(attempts):
            with tempfile.TemporaryDirectory() as tmp:
                t = trial(task, agent["name"], Path(tmp) / f"jobs_{i}", agent["model"])
            trials.append({k: t.get(k) for k in ("reward", "exception", "exit_code", "cost_usd")})
        out[spec] = agent | {"trials": trials}
    return {"agents": out, "attempts": attempts}


def summarise(result: dict) -> dict:
    """Per agent: n, successes (reward 1.0), ungraded trials, pass@1 and pass@k (k = n)."""
    rows = {}
    for spec, a in result["agents"].items():
        rewards = [t["reward"] for t in a["trials"]]
        n, c = len(rewards), sum(r == 1.0 for r in rewards)
        rows[spec] = {
            "rewards": rewards,
            "ungraded": sum(r is None for r in rewards),
            "pass@1": pass_at_k(n, c, 1) if n else 0.0,
            f"pass@{n}": pass_at_k(n, c, n) if n else 0.0,
            "solved": c > 0,
            "baseline": a["name"] in BASELINES,
        }
    return rows


def judge(result: dict) -> dict:
    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    rows = summarise(result)
    real = {s: r for s, r in rows.items() if not r["baseline"]}
    short = [s for s, a in result["agents"].items() if len(a["trials"]) < MIN_ATTEMPTS]
    ungraded = {s: r["ungraded"] for s, r in rows.items() if r["ungraded"]}
    solved = [s for s, r in real.items() if r["solved"]]
    flags = []
    if real and len(solved) == len(real):
        flags.append("every_agent_solves")
    if real and not solved:
        flags.append("no_agent_solves")
    checks = {
        "at_least_two_real_agents": check(len(real) >= MIN_AGENTS, sorted(real)),
        "three_attempts_each": check(not short, {"short": short}),
        "every_attempt_graded": check(not ungraded, ungraded),
        "neither_trivial_nor_unsolved": check(not flags, flags),
    }
    return {
        "gate": "G11",
        "pass": all(c["pass"] for c in checks.values()),
        "checks": checks,
        "flags": flags,
        "agents": rows,
    }

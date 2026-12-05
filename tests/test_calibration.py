"""G11 calibration (7.3): pass@1/pass@k, the two-real-agent rule, flags, every trial graded."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import cli, harbor
from factory.gates import calibration


def test_pass_at_k_matches_the_unbiased_estimator():
    assert calibration.pass_at_k(3, 0, 1) == 0.0
    assert calibration.pass_at_k(3, 1, 1) == pytest.approx(1 / 3)
    assert calibration.pass_at_k(3, 1, 3) == 1.0
    assert calibration.pass_at_k(4, 1, 2) == pytest.approx(0.5)


def test_agent_specs_keep_colons_in_the_model():
    assert calibration.parse_agent("nop") == {"name": "nop", "model": None}
    assert calibration.parse_agent("claude-code:anthropic/x:y") == {
        "name": "claude-code",
        "model": "anthropic/x:y",
    }


def fake_trials(rewards_by_agent):
    """A trial function replaying fixed rewards per agent name, recording its calls."""
    calls = []
    queues = {a: list(r) for a, r in rewards_by_agent.items()}

    def trial(task, agent, job_dir, model):
        calls.append((agent, model))
        return {"reward": queues[agent].pop(0), "exception": None, "exit_code": 0}

    return trial, calls


def judged(rewards_by_agent, attempts=3):
    specs = {a.split(":")[0]: a for a in rewards_by_agent}
    trial, calls = fake_trials({a.split(":")[0]: r for a, r in rewards_by_agent.items()})
    result = calibration.run("task", list(specs.values()), attempts, trial)
    return calibration.judge(result), calls


def failing(gate):
    return sorted(n for n, c in gate["checks"].items() if not c["pass"])


def test_two_real_agents_with_mixed_results_earn_the_badge():
    gate, calls = judged({"a:m1": [1.0, 0.0, 1.0], "b:m2": [0.0, 0.0, 0.0]})
    assert gate["pass"] and gate["flags"] == []
    assert gate["agents"]["a:m1"]["pass@1"] == pytest.approx(2 / 3)
    assert gate["agents"]["a:m1"]["pass@3"] == 1.0
    assert calls == [("a", "m1")] * 3 + [("b", "m2")] * 3


FLAGGED, TWO, GRADED = (
    "neither_trivial_nor_unsolved",
    "at_least_two_real_agents",
    "every_attempt_graded",
)


@pytest.mark.parametrize(
    ("rewards", "fails", "flags"),
    [
        ({"a": [1.0, 0, 0], "b": [0, 0, 1.0]}, [FLAGGED], ["every_agent_solves"]),
        ({"a": [0, 0, 0], "b": [0, 0, 0]}, [FLAGGED], ["no_agent_solves"]),
        # Only one real agent; the baselines neither count nor decide the flags.
        ({"a": [0, 1.0, 0], "oracle": [1.0] * 3, "nop": [0] * 3}, [TWO, FLAGGED],
         ["every_agent_solves"]),
        ({"a": [1.0, None, 0], "b": [0, 0, 0]}, [GRADED], []),
    ],
    ids=["every-agent-solves", "none-solves", "baselines-do-not-count", "ungraded-trial"],
)  # fmt: skip
def test_the_badge_fails_and_flags(rewards, fails, flags):
    gate, _ = judged(rewards)
    assert failing(gate) == sorted(fails) and gate["flags"] == flags


def test_fewer_than_three_attempts_fail():
    gate, _ = judged({"a": [1.0, 0], "b": [0, 0]}, attempts=2)
    assert failing(gate) == ["three_attempts_each"]


def test_calibrate_opens_the_setup_hosts_and_logs_each_known_cost(tmp_path, monkeypatch):
    (tmp_path / "factory.toml").write_text(
        '[calibration]\nagents = ["a:m1", "b:m2"]\nsetup_timeout_multiplier = 4.0\n'
        'setup_hosts = ["deb.debian.org", "downloads.claude.ai"]\n'
    )
    (tmp_path / "task").mkdir()
    (tmp_path / "task" / "task.toml").write_text("")
    cost, commands = {"a": 0.25, "b": None}, []

    def run(cmd, **kwargs):
        if cmd[0] != "docker":
            commands.append(cmd)
            agent, trial = cmd[cmd.index("-a") + 1], Path(cmd[cmd.index("-o") + 1]) / "job" / "t__1"
            trial.mkdir(parents=True)
            (trial / "result.json").write_text(json.dumps({
                "verifier_result": {"rewards": {"reward": 0.0}},
                "agent_result": {"cost_usd": cost[agent]},
            }))  # fmt: skip
        return subprocess.CompletedProcess(cmd, 0)

    fake = SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired)
    monkeypatch.setattr(harbor, "subprocess", fake)
    monkeypatch.setattr(cli, "_require_evidence_identity", lambda: None)
    monkeypatch.chdir(tmp_path)
    cli.main(["calibrate", "task", "--attempts", "1", "--evidence-dir", "ev"])
    flags = ["--allow-environment-host", "deb.debian.org", "--allow-environment-host",
             "downloads.claude.ai", "--agent-setup-timeout-multiplier", "4.0"]  # fmt: skip
    assert [c[c.index("-o") - len(flags) : c.index("-o")] for c in commands] == [flags, flags]
    log = (tmp_path / "reports" / "cost.jsonl").read_text().splitlines()
    assert [(r["role"], r["model"], r["cost_usd"]) for r in map(json.loads, log)] == [
        ("g11", "m1", 0.25)
    ]
    trials = json.loads((tmp_path / "ev" / "task" / "G11_trials.json").read_text())["agents"]
    assert [a["trials"][0]["cost_usd"] for a in trials.values()] == [0.25, None]

import json
import subprocess

from factory import harbor


def write_trial(job_dir, name, payload):
    trial = job_dir / "2026-01-01__00-00-00" / name
    trial.mkdir(parents=True)
    (trial / "result.json").write_text(json.dumps(payload))
    return trial


def test_read_trial_reward(tmp_path):
    trial = write_trial(
        tmp_path,
        "t__abc",
        {
            "verifier_result": {"rewards": {"reward": 1.0}},
            "exception_info": None,
            "agent_result": {"cost_usd": 0.42},
        },
    )
    assert harbor.read_trial(tmp_path) == {
        "reward": 1.0,
        "exception": None,
        "cost_usd": 0.42,
        "dir": str(trial),
    }


def test_read_trial_crash_has_null_reward_and_exception(tmp_path):
    write_trial(
        tmp_path,
        "t__abc",
        {"verifier_result": None, "exception_info": {"exception_type": "RuntimeError"}},
    )
    got = harbor.read_trial(tmp_path)
    assert got["reward"] is None and got["exception"] == "RuntimeError"


def test_read_trial_zero_reward_is_not_null(tmp_path):
    write_trial(tmp_path, "t__abc", {"verifier_result": {"rewards": {"reward": 0}}})
    assert harbor.read_trial(tmp_path)["reward"] == 0


def test_read_trial_without_exactly_one_trial_is_a_null_reward(tmp_path):
    assert harbor.read_trial(tmp_path)["reward"] is None
    write_trial(tmp_path, "a__1", {"verifier_result": {"rewards": {"reward": 1.0}}})
    write_trial(tmp_path, "b__2", {"verifier_result": {"rewards": {"reward": 1.0}}})
    got = harbor.read_trial(tmp_path)
    assert got["reward"] is None and "found 2" in got["exception"]


def test_a_trial_past_the_timeout_is_ungraded(tmp_path, monkeypatch):
    def run(cmd, **kwargs):
        if cmd[0] == "docker":
            return subprocess.CompletedProcess(cmd, 0)
        write_trial(tmp_path, "t__abc", {"verifier_result": {"rewards": {"reward": 1.0}}})
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(harbor.subprocess, "run", run)
    got = harbor.run_trial(tmp_path / "task", "nop", tmp_path)
    assert (got["reward"], got["exception"], got["exit_code"]) == (None, "TimeoutExpired", None)

import json
from pathlib import Path

import pytest

from factory import harbor, mechanics


def fake_harbor(monkeypatch, tmp_path, net, leak="no"):
    """Stand in for Harbor: nop 0.0, oracle 1.0, and test.sh logs the given net state."""
    monkeypatch.setattr(harbor, "lint", lambda task_dir, ignore=(): [])

    def run_trial(task_dir, agent, job_dir):
        if "broken" in str(task_dir):
            return {"reward": None, "exception": "RuntimeError", "dir": None, "exit_code": 0}
        trial = tmp_path / "trials" / Path(task_dir).name / agent
        (trial / "verifier").mkdir(parents=True)
        lines = f"net={net}\nuser=root\npristine_before_apply=yes\nagent_tmp_visible={leak}\n"
        if agent == "oracle":
            lines += "apply_exit=0\n"
        (trial / "verifier" / "mechanics.txt").write_text(lines)
        reward = 1.0 if agent == "oracle" else 0.0
        return {"reward": reward, "exception": None, "dir": str(trial), "exit_code": 0}

    monkeypatch.setattr(harbor, "run_trial", run_trial)
    (tmp_path / "repo" / mechanics.FIXTURE / "environment").mkdir(parents=True)
    (tmp_path / "repo" / mechanics.FIXTURE / "task.toml").write_text("[metadata]\n")
    return tmp_path / "repo"


def test_no_network_rewards_pass(tmp_path, monkeypatch):
    root = fake_harbor(monkeypatch, tmp_path, "down")
    assert mechanics.run(root) == 0
    report = json.loads((root / "reports" / "harbor_mechanics.json").read_text())
    assert report["ok"] and report["separate_verifier"]["ok"]
    assert report["oracle"]["observed"]["net"] == "down"
    assert "dir" not in report["nop"]  # no host-specific temp paths in committed evidence
    assert report["broken_environment"]["reward"] is None


@pytest.mark.parametrize("net", ["up", "missing"], ids=["network-reachable", "probe-absent"])
def test_reachable_or_unknown_network_fails(tmp_path, monkeypatch, net):
    root = fake_harbor(monkeypatch, tmp_path, net)
    assert mechanics.run(root) == 1


def test_verifier_that_can_see_the_agent_container_fails(tmp_path, monkeypatch):
    root = fake_harbor(monkeypatch, tmp_path, "down", leak="yes")
    assert mechanics.run(root) == 1
    report = json.loads((root / "reports" / "harbor_mechanics.json").read_text())
    assert report["separate_verifier"]["ok"] is False

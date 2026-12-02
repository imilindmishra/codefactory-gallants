"""make verify (5.3): one line, PASS only when every shipped package certifies at L4+."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from factory import verify

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def shipped(tmp_path, monkeypatch, clean_identity):
    monkeypatch.delenv("FACTORY_REPLAY", raising=False)  # verify sets it; keep it per test
    """Two package dirs; gates and certify stubbed (their logic is tested on its own)."""
    tasks = tmp_path / "tasks"
    for name in ("a", "b"):
        (tasks / name).mkdir(parents=True)
        (tasks / name / "task.toml").write_text("")
    levels = {"a": "L4", "b": "L5"}
    from factory.gates import core
    from factory.gates import levels as levels_mod

    ran = []

    def validate(root, task, gates, evidence):
        ran.append((task.name, tuple(gates), evidence))
        return [{"gate": g, "pass": True, "checks": {}} for g in gates], []

    def certify(task, evidence):
        lvl = levels[task.name]
        return {"level": lvl, "ships": lvl is not None and int(lvl[1:]) >= 4}

    monkeypatch.setattr(core, "validate", validate)
    monkeypatch.setattr(levels_mod, "certify", certify)
    chosen = {"selected": ["a", "b"], "rejected": {}, "enough": True}
    monkeypatch.setattr(verify, "selection", lambda root, tasks, ev, k, config: chosen)
    return tasks, levels, ran, chosen


def test_pass_line_with_count_and_minimum_level(shipped, tmp_path):
    tasks, levels, ran, chosen = shipped
    ok, line = verify.run(REPO, tasks, tmp_path / "evidence", expect=2)
    assert ok and line == "FACTORY_VERIFY: PASS tasks=2 min_level=L4"
    assert [(t, g) for t, g, _ in ran] == [("a", tuple(verify.GATES)), ("b", tuple(verify.GATES))]
    assert all(e != tmp_path / "evidence" for _, _, e in ran)  # gates write to a scratch copy


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda lv: None, "found 2 tasks"),
        (lambda lv: lv.update(b="L3"), "b level L3"),
        (lambda lv: lv.update(a=None), "a level None"),
    ],
    ids=["wrong-count", "below-l4", "no-level"],
)
def test_fail_line_names_the_reason(shipped, tmp_path, change, reason):
    tasks, levels, _, chosen = shipped
    change(levels)
    expect = 5 if reason.startswith("found") else 2
    ok, line = verify.run(REPO, tasks, tmp_path / "evidence", expect=expect)
    assert not ok and line.startswith("FACTORY_VERIFY: FAIL ") and reason in line


def test_api_keys_are_removed_and_only_replay_is_allowed(shipped, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.delenv("FACTORY_REPLAY", raising=False)
    tasks, _, _, chosen = shipped
    verify.run(REPO, tasks, tmp_path / "evidence", expect=2)
    assert "OPENAI_API_KEY" not in os.environ and "ANTHROPIC_API_KEY" not in os.environ
    assert os.environ["FACTORY_REPLAY"] == "1"


def test_a_void_identity_fails_before_any_gate(shipped, tmp_path, monkeypatch):
    from factory.evidence import provenance

    monkeypatch.setattr(
        provenance, "factory_identity", lambda repo=None: {"factory_commit": "unknown"}
    )
    tasks, _, ran, chosen = shipped
    ok, line = verify.run(REPO, tasks, tmp_path / "evidence", expect=2)
    assert not ok and "would never count" in line and ran == []


def test_recorded_cache_entries_must_be_committed_unchanged(tmp_path):
    root = tmp_path / "repo"
    (root / "cache" / "llm").mkdir(parents=True)
    (root / "reports").mkdir()
    entry = root / "cache" / "llm" / "k.json"
    entry.write_text("{}")
    sha = hashlib.sha256(b"{}").hexdigest()
    (root / "reports" / "cache_used.json").write_text(json.dumps({"cache/llm/k.json": sha}))
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    assert verify.cache_problems(root, root / "reports") == [
        "cache entry cache/llm/k.json is not committed"
    ]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "c"], check=True)
    assert verify.cache_problems(root, root / "reports") == []
    entry.write_text('{"changed": 1}')
    assert verify.cache_problems(root, root / "reports") == [
        "cache entry cache/llm/k.json differs from the run that used it"
    ]


def test_every_shipped_package_must_be_selected(shipped, tmp_path):
    """M5 review 1 (5.4): two packages of one subsystem cannot both ship."""
    tasks, _, _, chosen = shipped
    chosen.update(selected=["a"], enough=False, rejected={"b": ["subsystem 'x' is taken by a"]})
    ok, line = verify.run(REPO, tasks, tmp_path / "evidence", expect=2)
    assert not ok and "b is not selected (subsystem 'x' is taken by a)" in line


def test_a_short_selection_fails(shipped, tmp_path):
    tasks, _, _, chosen = shipped
    chosen.update(enough=False)
    ok, line = verify.run(REPO, tasks, tmp_path / "evidence", expect=2)
    assert not ok and "selection has 2 of 2 tasks" in line

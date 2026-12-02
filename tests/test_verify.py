"""make verify (5.3): one line, PASS only when every shipped package certifies at L4+."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from factory import verify

REPO = Path(__file__).resolve().parent.parent
REAL_ENVIRON = os.environ  # the process environment, held before any fixture swaps it


@pytest.fixture
def shipped(tmp_path, monkeypatch, clean_identity):
    # verify.run edits os.environ (keys removed, replay forced): give it a copy, so nothing leaks
    # into later tests (M5 review 7).
    monkeypatch.setattr(os, "environ", dict(os.environ))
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
    monkeypatch.setattr(verify, "origin_problems", lambda *a: [])  # tested on its own below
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


@pytest.fixture
def factory_repo(tmp_path):
    """A committed repo holding one package, its evidence and the run's cache record, as a
    live generate run would leave them."""
    root = tmp_path / "repo"
    task = root / "output" / "tasks" / "t1"
    wrong = root / "output" / "evidence" / "t1" / "wrong"
    task.mkdir(parents=True)
    wrong.mkdir(parents=True)
    (root / "cache" / "llm").mkdir(parents=True)
    (root / "reports").mkdir()
    (task / "task.toml").write_text('[metadata]\ngenerated_by = "live"\n')
    patch = "diff --git a/x b/x\n"
    (wrong / "R1.patch").write_text(patch)
    (root / "cache" / "llm" / "k1.json").write_text("{}")
    (wrong / "wrong.json").write_text(
        json.dumps(
            {
                "runner": "live",
                "results": {
                    "R1": {
                        "ok": True,
                        "patch_file": "R1.patch",
                        "patch_sha256": hashlib.sha256(patch.encode()).hexdigest(),
                        "attempts": [{"cache_key": "k1", "problems": []}],
                    }
                },
            }
        )
    )
    (root / "reports" / "cache_used.json").write_text("{}")
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "run"], check=True)
    return root


def origin(root):
    return verify.origin_problems(
        root,
        [root / "output" / "tasks" / "t1"],
        root / "output" / "tasks",
        root / "output" / "evidence",
        root / "reports",
    )


def test_committed_factory_output_passes_the_origin_check(factory_repo):
    assert origin(factory_repo) == []


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (
            lambda r: (r / "output/tasks/t1/task.toml").write_text(
                '[metadata]\ngenerated_by = "hand-written fixture"\n'
            ),
            "t1 was made by 'hand-written fixture'",
        ),
        (
            lambda r: (r / "output/evidence/t1/wrong/R1.patch").write_text("edited\n"),
            "R1.patch is not the patch its run recorded",
        ),
        (
            lambda r: (r / "output/evidence/t1/wrong/R1.patch").write_text("edited\n"),
            "output/evidence has uncommitted changes",
        ),
        (lambda r: (r / "reports/cache_used.json").unlink(), "cache_used.json has uncommitted"),
        (lambda r: (r / "cache/llm/k1.json").unlink(), "has no cached wrong_impl reply"),
        (
            lambda r: (r / "output/evidence/t1/wrong/wrong.json").unlink(),
            "t1 has no wrong.json",
        ),
    ],
    ids=[
        "hand-written-package",
        "edited-wrong-patch",
        "uncommitted-evidence",
        "no-cache-record",
        "no-cached-reply",
        "no-wrong-record",
    ],
)
def test_origin_check_rejects_output_the_factory_did_not_commit(factory_repo, change, problem):
    """M5 review 3, 4 (5.5)."""
    change(factory_repo)
    assert any(problem in p for p in origin(factory_repo)), origin(factory_repo)


def test_a_cache_record_that_never_was_committed_fails(tmp_path, factory_repo):
    subprocess.run(
        ["git", "-C", str(factory_repo), "rm", "-q", "--cached", "reports/cache_used.json"],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(factory_repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-qm",
            "x",
        ],
        check=True,
    )
    assert any("reports/cache_used.json is not committed" in p for p in origin(factory_repo))


def test_verify_leaves_the_real_environment_alone(shipped, tmp_path):
    """M5 review 7: verify's edits (keys removed, replay forced) must not leak out of a test."""
    before = dict(REAL_ENVIRON)
    tasks, _, _, _ = shipped
    verify.run(REPO, tasks, tmp_path / "evidence", expect=2)
    assert os.environ.get("FACTORY_REPLAY") == "1"  # the copy took the edit
    assert dict(REAL_ENVIRON) == before  # the process environment did not


@pytest.mark.parametrize(
    ("argv", "where", "reason"),
    [
        (["verify", "--expect", "x"], "repo", "--expect must be a whole number"),
        (["verify", "--no-such-flag"], "repo", "bad arguments: --no-such-flag"),
        (["verify"], "outside", "factory.toml"),
    ],
    ids=["bad-expect", "bad-flag", "outside-a-project"],
)
def test_every_verify_failure_path_prints_the_one_line(
    argv, where, reason, tmp_path, monkeypatch, capsys
):
    """M5 review 7 (5.8): exit 1 and exactly one FACTORY_VERIFY FAIL line on stdout."""
    from factory.cli import main

    monkeypatch.chdir(REPO if where == "repo" else tmp_path)
    assert main(argv) == 1
    out = capsys.readouterr()
    lines = out.out.splitlines()
    assert len(lines) == 1 and lines[0].startswith("FACTORY_VERIFY: FAIL ") and reason in lines[0]


def test_a_broken_factory_toml_still_gives_the_one_line(tmp_path, monkeypatch, capsys):
    from factory.cli import main

    (tmp_path / "factory.toml").write_text("this is [not toml\n")
    monkeypatch.chdir(tmp_path)
    assert main(["verify"]) == 1
    assert capsys.readouterr().out.startswith("FACTORY_VERIFY: FAIL TOMLDecodeError")

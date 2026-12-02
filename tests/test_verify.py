"""make verify (5.3): one line, PASS only when every shipped package certifies at L4+."""

import hashlib
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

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


BASE = {"src/pkg/m.py": "x = 1\n"}
ADAPTER = SimpleNamespace(
    PACKAGE="pkg", VENV_BIN=".venv/bin", TESTS_DIR="tests", TEST_CONFIG="pyproject.toml"
)
SOLUTION = (
    "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"
    "@@ -1 +1 @@\n-x = 1\n+x = 2\n"
)
REPLY = "FILE: src/pkg/m.py\n<<<<<<< SEARCH\nx = 2\n=======\nx = 3\n>>>>>>> REPLACE\n"
WRONG = (
    "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"
    "@@ -1 +1 @@\n-x = 1\n+x = 3\n"
)


def commit(root, message="run"):
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t"]
    if not (root / ".git").exists():
        subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", message, "--allow-empty"], check=True)


def write_run(root, *, generated_by="live", wrong=WRONG, reply=REPLY, role="wrong_impl", used=True):
    task = root / "output" / "tasks" / "t1"
    record_dir = root / "output" / "evidence" / "t1" / "wrong"
    (task / "solution").mkdir(parents=True, exist_ok=True)
    record_dir.mkdir(parents=True, exist_ok=True)
    (root / "cache" / "llm").mkdir(parents=True, exist_ok=True)
    (root / "reports").mkdir(exist_ok=True)
    (task / "task.toml").write_text(f'[metadata]\ngenerated_by = "{generated_by}"\n')
    (task / "solution" / "solution.patch").write_text(SOLUTION)
    (record_dir / "R1.patch").write_text(wrong)
    entry = json.dumps({"role": role, "text": reply})
    (root / "cache" / "llm" / "k1.json").write_text(entry)
    (record_dir / "wrong.json").write_text(
        json.dumps(
            {
                "runner": "replay" if generated_by == "replay" else "live",
                "results": {
                    "R1": {
                        "ok": True,
                        "patch_file": "R1.patch",
                        "patch_sha256": hashlib.sha256(wrong.encode()).hexdigest(),
                        "attempts": [{"cache_key": "k1", "problems": []}],
                    }
                },
            }
        )
    )
    record = {"cache/llm/k1.json": hashlib.sha256(entry.encode()).hexdigest()} if used else {}
    record |= write_semantic(root, task)
    (root / "reports" / "cache_used.json").write_text(json.dumps(record))
    commit(root)


MUTANT_REPLY = "MUTANT: off by one\nFILE: src/pkg/m.py\n<<<<<<< SEARCH\nx = 2\n=======\nx = 4\n>>>>>>> REPLACE\n"  # noqa: E501
NOT_EQUIVALENT = '{"equivalent": false, "reason": "x differs"}'


def write_semantic(root, task):
    """semantic/ as generate leaves it (7.5b), each reply written to the cache as a live
    runner would; returns the cache_used entries."""
    from factory.agents.runner import AgentResult
    from factory.gates import semantic

    (task / "instruction.md").write_text("Set x.\n")
    replies = {"mutant": MUTANT_REPLY, "triage_a": NOT_EQUIVALENT, "triage_b": NOT_EQUIVALENT}
    used = {}

    class Live:
        kind = "live"

        def run(self, role, messages):
            text = replies[role]
            entry = json.dumps({"role": role, "text": text})
            (root / "cache" / "llm" / f"{role}.json").write_text(entry)
            used[f"cache/llm/{role}.json"] = hashlib.sha256(entry.encode()).hexdigest()
            return AgentResult(text, "m", "p", "l", False, 0.0, role)

    semantic.make(Live(), ADAPTER, task, BASE, root / "output/evidence/t1/semantic")
    return used


@pytest.fixture
def factory_repo(tmp_path):
    """A committed repo holding one package, its evidence and the run's cache record, as a
    live generate run would leave them."""
    root = tmp_path / "repo"
    write_run(root)
    return root


def origin(root):
    return verify.origin_problems(
        root,
        [root / "output" / "tasks" / "t1"],
        root / "output" / "tasks",
        root / "output" / "evidence",
        root / "reports",
        BASE,
        ADAPTER,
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
        (
            lambda r: (r / "output/evidence/t1/semantic/semantic.json").unlink(),
            "t1 has no semantic/semantic.json",
        ),
        (
            lambda r: (r / "output/evidence/t1/semantic/s001.py").write_text("x = 5\n"),
            "s001.py is not the file its run recorded",
        ),
        (
            lambda r: (r / "cache/llm/mutant.json").write_text(
                json.dumps({"role": "mutant", "text": MUTANT_REPLY.replace("x = 4", "x = 6")})
            ),
            "its mutants differ from what the cached mutant reply makes",
        ),
        (
            lambda r: (r / "cache/llm/triage_b.json").write_text(
                json.dumps({"role": "triage_b", "text": '{"equivalent": true, "reason": "r"}'})
            ),
            "s001 triage_b verdict differs from its cached reply",
        ),
        (lambda r: (r / "cache/llm/mutant.json").unlink(), "mutant reply is not in the cache"),
    ],
    ids=[
        "hand-written-package",
        "edited-wrong-patch",
        "uncommitted-evidence",
        "no-cache-record",
        "no-cached-reply",
        "no-wrong-record",
        "no-semantic-record",
        "edited-semantic-mutant",
        "changed-mutant-reply",
        "changed-triage-reply",
        "no-mutant-reply",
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

    monkeypatch.chdir(REPO if where == "repo" else "/")  # tmp_path may be inside the repo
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


def test_the_reviewers_forged_repo_fails(tmp_path):
    """M5 review 2, finding 1: typed-in generated_by, a recomputed hash, an unrelated cache
    entry and an empty cache record passed the first origin check."""
    root = tmp_path / "forge"
    write_run(root, generated_by="replay", wrong=WRONG.replace("x = 3", "x = 9"), role="spec",
              reply="unrelated", used=False)  # fmt: skip
    problems = origin(root)
    assert any("is a 'spec' reply, not wrong_impl" in p for p in problems)
    assert any("is not in cache_used.json" in p for p in problems)


@pytest.mark.parametrize(
    ("kwargs", "problem"),
    [
        ({"wrong": WRONG.replace("x = 3", "x = 9")}, "differs from its cached reply"),
        ({"role": "spec"}, "is a 'spec' reply, not wrong_impl"),
        ({"used": False}, "is not in cache_used.json"),
        ({"reply": "no edit blocks here"}, "cannot be rebuilt from its cached reply"),
    ],
    ids=["hand-edited-patch-with-its-hash", "wrong-role", "not-in-cache-record", "garbage-reply"],
)
def test_each_wrong_patch_must_be_what_its_cached_reply_makes(tmp_path, kwargs, problem):
    root = tmp_path / "repo"
    write_run(root, **kwargs)
    assert any(problem in p for p in origin(root)), origin(root)


def test_a_package_without_a_reference_patch_is_reported_not_a_crash(factory_repo):
    (factory_repo / "output/tasks/t1/solution/solution.patch").unlink()
    assert any("has no solution/solution.patch" in p for p in origin(factory_repo))


# -- 7.11: wrong patches replay over the files generate gave wrong.make -----------------------
DOC_BASE = {**BASE, "CHANGES.md": "# Changes\n"}
SOLUTION_WITH_DOCS = SOLUTION + (
    "diff --git a/CHANGES.md b/CHANGES.md\n--- a/CHANGES.md\n+++ b/CHANGES.md\n"
    "@@ -1 +1,2 @@\n # Changes\n+- x is 2\n"
)
WRONG_WITH_DOCS = WRONG + (
    "diff --git a/CHANGES.md b/CHANGES.md\n--- a/CHANGES.md\n+++ b/CHANGES.md\n"
    "@@ -1 +1,2 @@\n # Changes\n+- x is 2\n"
)


def test_a_reference_that_also_edits_docs_replays():
    """M5 review 3: 1. The reviewer's case: solution plus CHANGES.md; the wrong patch keeps the
    doc edit. Over the generation files it rebuilds; over the source dir alone it cannot."""
    entry = {"role": "wrong_impl", "text": REPLY}
    assert (
        verify.replay_problem(entry, WRONG_WITH_DOCS, SOLUTION_WITH_DOCS, DOC_BASE, ADAPTER) is None
    )
    assert "cannot be rebuilt" in verify.replay_problem(
        entry, WRONG_WITH_DOCS, SOLUTION_WITH_DOCS, BASE, ADAPTER
    )


def test_verify_exports_the_files_generate_gave_wrong_make(monkeypatch):
    from factory import environment
    from factory.stages import generate

    asked = []
    adapter = SimpleNamespace(
        SOURCE_DIR="src/pkg", TESTS_DIR="tests", TEST_CONFIG="pyproject.toml", DOC_PATHS=("docs",)
    )
    monkeypatch.setattr(environment, "load_adapter", lambda config: adapter)
    monkeypatch.setattr(environment, "ensure_images", lambda root: ("img", None))
    monkeypatch.setattr(
        environment, "export_files", lambda image, workdir, paths: asked.append(paths) or {}
    )
    verify.base_files(REPO, {"environment": {"workdir": "/app"}})
    assert asked == [generate.generation_paths(adapter)]
    assert asked[0] == ["src/pkg", "tests", "pyproject.toml", "docs"]


def test_a_wrong_patch_accepted_on_its_second_attempt_replays_from_that_attempt(tmp_path):
    """The record's last attempt is the accepted one; the rejected first reply is not used."""
    root = tmp_path / "repo"
    write_run(root)
    record_path = root / "output/evidence/t1/wrong/wrong.json"
    record = json.loads(record_path.read_text())
    entry = json.dumps({"role": "wrong_impl", "text": "an unappliable first reply"})
    (root / "cache/llm/k0.json").write_text(entry)
    used = json.loads((root / "reports/cache_used.json").read_text())
    used["cache/llm/k0.json"] = hashlib.sha256(entry.encode()).hexdigest()
    (root / "reports/cache_used.json").write_text(json.dumps(used))
    record["results"]["R1"]["attempts"].insert(0, {"cache_key": "k0", "problems": ["no edits"]})
    record_path.write_text(json.dumps(record))
    commit(root, "attempt 2")
    assert origin(root) == []
    # And the attempt that counts is the last: swap them and replay fails.
    record["results"]["R1"]["attempts"].reverse()
    record_path.write_text(json.dumps(record))
    commit(root, "swapped")
    assert any("cannot be rebuilt" in p for p in origin(root))

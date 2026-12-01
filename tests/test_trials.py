import json
from pathlib import Path

import pytest

from factory import harbor
from factory.evidence import trials

# Real pytest 9 JUnit output for one test of each kind (hostname, times and paths scrubbed).
KINDS = (Path(__file__).parent / "fixtures" / "junit" / "kinds.xml").read_text()
T = "tests/test_kinds.py::"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("test_pass", {"outcome": "passed"}),
        ("test_assert", {"outcome": "failed", "kind": "assertion", "type": "AssertionError"}),
        (
            "test_missing_symbol",
            {"outcome": "failed", "kind": "missing_symbol", "type": "ImportError"},
        ),
        (
            "test_missing_attr",
            {"outcome": "failed", "kind": "missing_symbol", "type": "AttributeError"},
        ),
        ("test_other_exc", {"outcome": "failed", "kind": "exception", "type": "ValueError"}),
        ("test_setup_error", {"outcome": "error", "kind": "setup"}),
        ("test_skip", {"outcome": "skipped"}),
        ("test_xfail", {"outcome": "xfailed"}),
    ],
    ids=lambda v: v if isinstance(v, str) else None,
)
def test_each_failure_kind_is_classified(name, expected):
    records, _ = trials.classify(KINDS, [T + name])
    record = records[T + name]
    assert {k: record[k] for k in expected} == expected


def test_collection_error_and_missing_are_distinguished():
    ids = ["tests/test_collect_err.py::test_never", T + "test_not_in_junit"]
    records, broken = trials.classify(KINDS, ids)
    assert broken == ["tests.test_collect_err"]
    assert records[ids[0]] == {"outcome": "collection_error"}
    assert records[ids[1]] == {"outcome": "missing"}


def make_task(tmp_path, f2p, p2p):
    task = tmp_path / "task"
    (task / "tests").mkdir(parents=True)
    (task / "tests" / "fail_to_pass.json").write_text(json.dumps(f2p))
    (task / "tests" / "pass_to_pass.json").write_text(json.dumps(p2p))
    return task


def make_trial(tmp_path, junit, reward):
    trial = tmp_path / "jobs" / "t" / "task__abc"
    (trial / "verifier").mkdir(parents=True)
    if junit is not None:
        (trial / "verifier" / "junit.xml").write_text(junit)
    return {"reward": reward, "exception": None, "dir": str(trial), "exit_code": 0}


def test_summarise_records_every_listed_test_and_checks_harbors_reward(tmp_path):
    task = make_task(tmp_path, [T + "test_missing_symbol", T + "test_pass"], [T + "test_pass"])
    ev = trials.summarise(make_trial(tmp_path, KINDS, 0.5), task, "nop", "g2")
    assert ev["fail_to_pass_counts"] == {"failed:missing_symbol": 1, "passed": 1}
    assert ev["pass_to_pass_counts"] == {"passed": 1} and ev["pass_to_pass_not_passed"] == {}
    assert ev["collection_errors"] == ["tests.test_collect_err"]
    assert ev["reward_recomputed"] == 0.5 and ev["reward_consistent"] is True


def test_summarise_flags_a_reward_that_disagrees_with_the_junit(tmp_path):
    task = make_task(tmp_path, [T + "test_assert"], [T + "test_pass"])
    ev = trials.summarise(make_trial(tmp_path, KINDS, 1.0), task, "oracle", "g3")
    assert ev["reward_recomputed"] == 0.0 and ev["reward_consistent"] is False


def test_summarise_without_junit_says_so(tmp_path):
    task = make_task(tmp_path, [T + "test_pass"], [])
    ev = trials.summarise(make_trial(tmp_path, None, None), task, "nop", "g2")
    assert ev["junit_found"] is False and "fail_to_pass" not in ev


def test_run_and_record_writes_the_evidence_file(tmp_path, monkeypatch):
    task = make_task(tmp_path, [T + "test_pass"], [])
    monkeypatch.setattr(
        harbor, "run_trial", lambda task_dir, agent, job_dir: make_trial(tmp_path, KINDS, 1.0)
    )
    out = tmp_path / "evidence" / "task" / "g3_oracle_1.json"
    trials.run_and_record(task, "oracle", out, "g3-1")
    saved = json.loads(out.read_text())
    assert saved["label"] == "g3-1" and saved["reward"] == 1.0 and saved["reward_consistent"]

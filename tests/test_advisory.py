"""G12 (7.7): the harbor check report judged, advisory, and its cost counted in the budget."""

import json

import pytest

from factory.gates import advisory, levels


def report(**checks):
    return {
        "results": [{
            "task_name": "t",
            "cost_usd": 0.4,
            "error": None,
            "checks": {n: {"outcome": o, "explanation": f"{n}: {o}"} for n, o in checks.items()},
        }],
        "error": None,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("rep", "ok", "failing"),
    [
        (report(a="pass", b="not_applicable"), True, []),
        (report(a="pass", b="fail"), False, ["b"]),
        ({"results": [], "error": "no check_report.json (exit 1): boom"}, False, ["check_ran"]),
        ({"results": [{"task_name": "t", "error": "agent died", "checks": {}}], "error": None},
         False, ["check_ran"]),
    ],
    ids=["clean", "a-criterion-fails", "no-report", "trial-error"],
)  # fmt: skip
def test_g12_judge(rep, ok, failing):
    gate = advisory.judge(rep)
    assert gate["pass"] is ok and gate["advisory"] is True
    assert sorted(n for n, c in gate["checks"].items() if not c["pass"]) == failing


def test_g12_never_changes_the_level():
    assert levels.ADVISORY == "G12"
    assert all("G12" not in gates for _, gates in levels.LEVELS)


def test_its_cost_is_counted_by_the_budget(tmp_path):
    from factory.agents.runner import AgentRunner

    advisory.log_cost(tmp_path, "m", advisory.judge(report(a="pass"))["cost_usd"])
    line = json.loads((tmp_path / "reports" / "cost.jsonl").read_text())
    assert line["role"] == "g12" and line["cost_usd"] == 0.4
    assert AgentRunner(tmp_path, {"budget": {"usd": 1.0}}).spent_usd() == 0.4


def trial_dir(tmp_path, checks=None):
    """A finished harbor check trial whose verifier never ran (Harbor 0.25.0)."""
    t = tmp_path / "trial"
    (t / "artifacts").mkdir(parents=True)
    (t / "result.json").write_text(json.dumps({"agent_result": {"cost_usd": 0.05}}))
    if checks is not None:
        (t / "artifacts" / "check-result.json").write_text(json.dumps(checks))
    return t


ERRORED = {
    "task_name": "t",
    "error": "Check trial failed with DownloadVerifierDirError",
    "checks": {},
}


def rubric_checks(**overrides):
    from harbor.cli.quality_checker.models import load_rubric

    out = {c.name: {"outcome": "pass", "explanation": "fine"} for c in load_rubric().criteria}
    return out | overrides


def test_a_finished_review_is_recovered_when_harbors_verifier_never_ran(tmp_path):
    r = advisory.recover(
        ERRORED,
        trial_dir(tmp_path, rubric_checks(typos={"outcome": "fail", "explanation": "a typo"})),
    )
    assert r["error"] is None and r["recovered"].startswith("Check trial failed")
    assert r["cost_usd"] == 0.05
    gate = advisory.judge({"results": [r], "error": None})
    assert (
        not gate["pass"]
        and not gate["checks"]["typos"]["pass"]
        and gate["checks"]["check_ran"]["pass"]
    )


@pytest.mark.parametrize(
    "checks",
    [None, {"typos": {"outcome": "pass", "explanation": "x"}}, "not-a-dict"],
    ids=["no-artifact", "missing-criteria", "not-a-dict"],
)
def test_without_a_valid_artifact_the_error_stands_but_the_cost_counts(tmp_path, checks):
    r = advisory.recover(ERRORED, trial_dir(tmp_path, checks))
    assert r["error"] and r["cost_usd"] == 0.05 and "recovered" not in r
    assert not advisory.judge({"results": [r], "error": None})["checks"]["check_ran"]["pass"]

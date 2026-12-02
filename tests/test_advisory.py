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

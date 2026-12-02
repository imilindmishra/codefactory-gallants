"""8.12 (M8 review 2: 5): spend is read through one validated reader; a bad row never lowers or
switches off the budget, and never silently disappears."""

import json

import pytest

from factory.agents import runner as ar
from factory.evidence import spend


def reports_with(tmp_path, fix_cost):
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "cost.jsonl").write_text('{"cost_usd": 2.47, "role": "spec", "model": "m"}\n')
    (reports / "manual_fixes.jsonl").write_text(json.dumps({"cost_usd": fix_cost}) + "\n")
    return reports


def test_valid_spend_is_the_sum_of_both_logs(tmp_path):
    assert spend.total(reports_with(tmp_path, 0.0944)) == pytest.approx(2.5644)


@pytest.mark.parametrize(
    "bad",
    [-2.47, float("nan"), float("inf"), "0.0944", None, True],
    ids=["negative", "nan", "infinite", "string", "missing", "bool"],
)
def test_a_bad_cost_row_is_an_error_everywhere(tmp_path, bad):
    """-2.47 used to lower spent to 0.0014; NaN made every budget comparison false (budget off);
    a string raised TypeError in the runner yet the funnel page read it as $0.09."""
    from factory import report

    reports = reports_with(tmp_path, bad)
    with pytest.raises(spend.SpendError, match="cost_usd must be"):
        spend.total(reports)
    runner = ar.AgentRunner(tmp_path, {"budget": {"usd": 25.0}})
    with pytest.raises(ar.AgentError, match="budget not enforceable"):
        runner.spent_usd()
    (reports / "funnel.json").write_text('{"passed": {}, "rejected": {}}')
    page = report.funnel_page(reports)
    assert "Spend unknown" in page and "plus $" not in page


def test_a_line_that_is_not_json_is_an_error(tmp_path):
    reports = reports_with(tmp_path, 0.1)
    with (reports / "cost.jsonl").open("a") as f:
        f.write("{oops\n")
    with pytest.raises(spend.SpendError, match="cost.jsonl:2: not JSON"):
        spend.total(reports)


def test_a_paid_call_is_refused_when_the_spend_log_is_bad(tmp_path):
    """The budget check runs before any paid call: a bad log stops the call instead of being
    treated as zero spend."""
    reports = reports_with(tmp_path, float("nan"))
    cfg = {
        "providers": {"p": {"base_url": "https://x.invalid/v1", "api_key_env": "K"}},
        "roles": {"spec": {"provider": "p", "model": "m", "max_tokens": 10}},
        "prices": {"m": {"input_usd_per_mtok": 1.0, "output_usd_per_mtok": 1.0}},
        "budget": {"usd": 25.0},
    }
    calls = []
    run = ar.AgentRunner(tmp_path, cfg, transport=lambda *a: calls.append(a), env={"K": "x"})
    with pytest.raises(ar.AgentError, match="budget not enforceable"):
        run.run("spec", [{"role": "user", "content": "hi"}])
    assert calls == [] and reports.exists()

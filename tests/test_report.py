"""8.1: quality card per task and the funnel page, from the JSON only."""

import json

from factory import report

INSTRUCTION = """# Add `widget` to `pkg`

Text.

## Requirements

- **R1 (NEW).** `pkg.widget()` returns <b>1</b>.
- **R2 (PRESERVED).** Nothing else changes.
"""


def make_task(tmp_path, cert, gates):
    task = tmp_path / "tasks" / "t1"
    (task / "tests").mkdir(parents=True)
    (task / "task.toml").write_text(
        '[metadata]\nsubsystem = "pkg.core"\ntarget_mistake = "off by one"\n'
        'generated_by = "live"\nbase_commit = "abc"\n'
    )
    (task / "instruction.md").write_text(INSTRUCTION)
    (task / "tests" / "fail_to_pass.json").write_text('["a", "b"]')
    (task / "tests" / "pass_to_pass.json").write_text('["c"]')
    ev = tmp_path / "ev" / "t1"
    ev.mkdir(parents=True)
    (ev / "certificate.json").write_text(json.dumps(cert))
    for name, data in gates.items():
        (ev / f"{name}.json").write_text(json.dumps(data))
    return task, ev


CERT = {
    "level": "L4", "ships": True, "provenance": {"factory_commit": "f" * 40},
    "gates": {"G1": {"pass": True, "stale": False}, "G6": {"pass": True, "stale": True},
              "G7": {"pass": False, "stale": False}, "G8": {"pass": False, "stale": False}},
}  # fmt: skip
G7 = {
    "pass": False, "scores": {"raw": 0.8, "triaged": 0.85},
    "checks": {"triaged_kill_rate_at_least_90_percent": {"pass": False, "detail": {
        "killed": 17, "total": 20, "equivalent": 0,
        "survivors": [{"id": "m3", "family": "constant_swap", "diff": "-x = 1\n+x = <2>"}]}}},
}  # fmt: skip


def test_the_card_shows_the_certificate_and_every_gate_from_the_json(tmp_path):
    task, ev = make_task(tmp_path, CERT, {"G7": G7, "G8": {"pass": True, "checks": {}}})
    html = report.card(task, ev)
    assert "<code>widget</code>" in html and "<code>pkg</code>" in html  # code spans
    assert "&lt;b&gt;1&lt;/b&gt;" in html and "<b>1</b>" not in html  # task text is escaped
    assert (
        "L4 (ships)" in html and "off by one" in html and "2 fail-to-pass, 1 pass-to-pass" in html
    )
    assert '<td>G6</td><td><span class="fail">stale</span>' in html  # stale is never a pass
    assert '<td>G9</td><td><span class="muted">not run</span>' in html
    assert "triaged_kill_rate_at_least_90_percent" in html and "x = &lt;2&gt;" in html
    assert "raw 0.8, triaged 0.85: 17 of 20 killed" in html
    # A gate rerun after the certificate is shown as such, never merged into the verdict.
    assert "G8.json now says pass: rerun certify" in html


def test_the_funnel_page_follows_the_pipeline_order_with_rejections_and_cost(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "funnel.json").write_text(json.dumps({
        "runner": "live", "aborted": "BudgetExceeded: spent", "repair_rounds": 2,
        "passed": {"gates": 1, "proposed": 20, "novel": 6}, "rejected": {"novel": 13},
    }))  # fmt: skip
    (reports / "rejections.json").write_text(
        json.dumps([{"card_id": "card-02", "stage": "novel", "reasons": ["upstream hit <x>"]}])
    )
    cost = tmp_path / "cost.jsonl"
    cost.write_text('{"cost_usd": 1.25}\n{"cost_usd": 0.5}\n')
    html = report.funnel_page(reports, cost)
    assert (
        html.index("<td>proposed</td>")
        < html.index("<td>novel</td>")
        < html.index("<td>gates</td>")
    )
    assert "Aborted: BudgetExceeded" in html and "Repair rounds: 2" in html
    assert "$1.75, 2 calls" in html and "upstream hit &lt;x&gt;" in html


def test_write_makes_a_card_per_package_and_the_funnel_page(tmp_path):
    task, ev = make_task(tmp_path, CERT, {})
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "funnel.json").write_text('{"passed": {}, "rejected": {}}')
    written = report.write(
        tmp_path / "tasks", tmp_path / "ev", tmp_path / "reports", tmp_path / "none"
    )
    assert written == [ev / "card.html", tmp_path / "reports" / "funnel.html"]

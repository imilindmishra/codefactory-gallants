"""8.1: quality card per task and the funnel page, from the JSON only."""

import json

import pytest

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


G7 = {
    "pass": False, "scores": {"raw": 0.8, "triaged": 0.85},
    "checks": {"triaged_kill_rate_meets_threshold": {"pass": False, "detail": {
        "killed": 17, "total": 20, "equivalent": 0,
        "survivors": [{"id": "m3", "family": "constant_swap", "diff": "-x = 1\n+x = <2>"}]}}},
}  # fmt: skip


@pytest.fixture
def fresh_by_package(monkeypatch):
    """Freshness by package hash only: the factory-commit half of `fresh` needs a clean tree,
    which a test run cannot promise. Package changes are what 8.6 is about."""
    from factory.evidence import provenance

    monkeypatch.setattr(
        provenance, "fresh",
        lambda prov, sha, ev, source=None: prov.get("package_sha256") == sha,
    )  # fmt: skip
    monkeypatch.setattr(provenance, "source_sha256", lambda: "src")


def certified(tmp_path, gates_pass, level="L4", ships=True):
    """A package whose gate files and certificate were written for its current content."""
    from factory.evidence import provenance

    task, ev = make_task(tmp_path, {}, {})
    prov = {"package_sha256": provenance.tree_sha256(task), "factory_commit": "f" * 40}
    from factory.gates import levels

    for name, ok in gates_pass.items():
        data = G7 if name == "G7" else {"pass": ok, "checks": {"c": {"pass": ok}}}
        # G5 and G6 count only with exactly the inputs they depend on recorded (M4 review 2).
        needed = levels.required_inputs(task, name) or set()
        gate_prov = prov | {"inputs": dict.fromkeys(needed)}
        (ev / f"{name}.json").write_text(json.dumps(data | {"pass": ok, "provenance": gate_prov}))
    (ev / "certificate.json").write_text(
        json.dumps({"level": level, "ships": ships, "provenance": prov})
    )
    return task, ev


L4 = {"G1": True, "G2": True, "G3": True, "G4": True, "G5": True, "G6": True, "G7": True}


def test_a_fresh_certificate_that_agrees_ships(tmp_path, fresh_by_package):
    task, ev = certified(tmp_path, L4)
    html = report.card(task, ev)
    assert "L4 (ships)" in html and '<td>G9</td><td><span class="muted">not run</span>' in html
    assert "<code>widget</code>" in html and "<code>pkg</code>" in html  # code spans
    assert "&lt;b&gt;1&lt;/b&gt;" in html and "<b>1</b>" not in html  # task text is escaped
    assert "off by one" in html and "2 fail-to-pass, 1 pass-to-pass" in html


def test_a_package_changed_after_certification_does_not_ship(tmp_path, fresh_by_package):
    """M8 review 1: 1. The reviewer edited solve.sh and added a requirement; the card said
    "L4 (ships)"."""
    task, ev = certified(tmp_path, L4)
    (task / "solution").mkdir()
    (task / "solution" / "solve.sh").write_text("echo tampered\n")
    html = report.card(task, ev)
    assert "(ships)" not in html and "stale: does not ship" in html
    assert '<td>G1</td><td><span class="fail">stale</span>' in html


def test_failing_checks_come_only_from_fresh_gate_files(tmp_path, fresh_by_package):
    """M8 review 1: 2. The verdict and the failing checks must describe the same evidence."""
    task, ev = certified(tmp_path, L4 | {"G7": False}, level="L4")
    html = report.card(task, ev)
    assert "(ships)" not in html and "fresh evidence now earns L3" in html
    assert "triaged_kill_rate_meets_threshold" in html  # G7 is fresh: its failing check shows
    assert "raw 0.8, triaged 0.85: 17 of 20 killed" in html and "x = &lt;2&gt;" in html
    (task / "instruction.md").write_text(INSTRUCTION + "- **R9 (NEW).** Fake.\n")
    html = report.card(task, ev)  # now every gate file is stale: no failing checks are listed
    assert "triaged_kill_rate_meets_threshold" not in html.split("<h2>Mutation")[0]


def test_g7_evidence_under_the_legacy_check_name_still_reads(tmp_path, fresh_by_package):
    """Plan 8.15: the check was renamed; G7.json written before that keeps the old name."""
    from factory.gates import mutation

    task, ev = certified(tmp_path, L4)
    g7 = json.loads((ev / "G7.json").read_text())
    g7["checks"] = {mutation.LEGACY_KILL_RATE_CHECK: g7["checks"].pop(mutation.KILL_RATE_CHECK)}
    (ev / "G7.json").write_text(json.dumps(g7))
    assert "17 of 20 killed" in report.card(task, ev)


def test_no_certificate_does_not_ship(tmp_path, fresh_by_package):
    task, ev = make_task(tmp_path, {}, {})
    (ev / "certificate.json").unlink()
    assert "no certificate: does not ship" in report.card(task, ev)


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
    assert "$1.75 in 2 entries" in html and "upstream hit &lt;x&gt;" in html


def test_write_makes_a_card_per_package_and_the_funnel_page(tmp_path, fresh_by_package):
    task, ev = make_task(tmp_path, {}, {})
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "funnel.json").write_text('{"passed": {}, "rejected": {}}')
    written = report.write(
        tmp_path / "tasks", tmp_path / "ev", tmp_path / "reports", tmp_path / "none"
    )
    assert written == [ev / "card.html", tmp_path / "reports" / "funnel.html"]


# -- 8.7: robustness --------------------------------------------------------------------------
INJECT = "<script>alert(1)</script>"


@pytest.mark.parametrize(
    "breakage",
    [
        lambda task, ev: (task / "instruction.md").unlink(),
        lambda task, ev: (ev / "G5.json").write_text('{"pass": tr'),
        lambda task, ev: (ev / "G9.json").write_text("[]"),
    ],
    ids=["no-instruction", "truncated-gate-json", "gate-json-not-a-dict"],
)
def test_one_bad_package_gets_an_error_card_and_the_others_still_get_theirs(
    tmp_path, fresh_by_package, breakage
):
    """M8 review 1: 3. Each of these raised a traceback, and inside generate stopped every page."""
    task, ev = certified(tmp_path, L4 | {"G9": True})
    good = tmp_path / "tasks" / "t2"
    import shutil

    shutil.copytree(task, good)
    breakage(task, ev)
    errors = []
    written = report.write(
        tmp_path / "tasks", tmp_path / "ev", tmp_path / "r", tmp_path / "c", errors
    )
    assert len(written) == 2 and len(errors) == 1 and errors[0].startswith("t1: ")
    assert "does not ship" in (ev / "card.html").read_text()
    assert (tmp_path / "ev" / "t2" / "card.html").read_text().startswith("<!doctype html>")


def test_a_missing_tasks_dir_is_an_error_not_zero_pages(tmp_path, monkeypatch, capsys):
    """M8 review 1: 4."""
    from factory import cli

    with pytest.raises(ValueError, match="no tasks dir"):
        report.write(tmp_path / "nope", tmp_path, tmp_path, tmp_path / "c")
    (tmp_path / "factory.toml").write_text("")
    monkeypatch.chdir(tmp_path)
    assert cli.main(["report", "--tasks-dir", "nope"]) == 2


def test_every_value_from_evidence_is_escaped(tmp_path, fresh_by_package):
    """M8 review 1: 5. Planted strings in numeric fields used to come out as live markup."""
    task, ev = certified(tmp_path, L4)
    g7 = json.loads((ev / "G7.json").read_text())
    g7["scores"] = {"raw": INJECT, "triaged": INJECT}
    g7["checks"]["triaged_kill_rate_meets_threshold"]["detail"].update(
        killed=INJECT, total=INJECT, equivalent=INJECT
    )
    (ev / "G7.json").write_text(json.dumps(g7))
    assert "<script>" not in report.card(task, ev)
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "funnel.json").write_text(json.dumps({
        "passed": {"proposed": INJECT}, "rejected": {"novel": INJECT}, "repair_rounds": INJECT,
        "runner": INJECT,
    }))  # fmt: skip
    assert "<script>" not in report.funnel_page(reports)


def test_rejection_reasons_are_shown_whole_and_rejected_only_stages_stay(tmp_path):
    """M8 review 1: 5 (truncation), suspicions 17 and 18."""
    reports = tmp_path / "reports"
    reports.mkdir()
    long_reason = "x" * 500 + " & the end"
    (reports / "funnel.json").write_text(json.dumps(
        {"passed": {"proposed": 20, "valid_card": 19, "novel": 6, "spec": 2},
         "rejected": {"novel": 13, "made_up_stage": 1}}
    ))  # fmt: skip
    (reports / "selection.json").write_text('{"k": 1}')
    (reports / "rejections.json").write_text(
        json.dumps([{"card_id": "c", "stage": "novel", "reasons": [long_reason]}])
    )
    html = report.funnel_page(reports)
    assert "x" * 500 + " &amp; the end" in html
    assert "<td>made_up_stage</td>" in html and "Tasks requested: 1" in html
    assert "<td>spec</td><td>2</td><td>0</td><td>4</td>" in html  # 6 novel, 2 reached spec


def test_stale_mutation_and_solver_sections_show_no_numbers(tmp_path, fresh_by_package):
    """8.14 (M8 review 2: 7): G7 and G8 numbers come only from a fresh gate file."""
    task, ev = certified(tmp_path, L4 | {"G8": True})
    (ev / "G8_attempts.json").write_text(json.dumps({"attempts": [{"reward": 0.25}]}))
    html = report.card(task, ev)
    assert "raw 0.8, triaged 0.85" in html and "rewards [0.25]" in html
    (task / "instruction.md").write_text(INSTRUCTION + "- **R9 (NEW).** Fake.\n")
    html = report.card(task, ev)  # every gate file is now stale
    assert "0.85" not in html and "17 of 20" not in html and "x = &lt;2&gt;" not in html
    assert "0.25" not in html
    assert "G7 evidence is stale" in html and "G8 evidence is stale" in html


@pytest.mark.parametrize("gate", ["G11", "G12"])
@pytest.mark.parametrize("content", ['{"pass": tr', "[]"], ids=["truncated", "not-a-dict"])
def test_a_malformed_badge_or_advisory_file_is_unreadable_in_its_row_only(
    tmp_path, fresh_by_package, gate, content
):
    """8.14 (M8 review 2: 8): G11 and G12 never change the level, so they never break the card."""
    task, ev = certified(tmp_path, L4)
    (ev / f"{gate}.json").write_text(content)
    html = report.card(task, ev)
    assert "L4 (ships)" in html and "No card" not in html
    assert f'<td>{gate}</td><td><span class="fail">unreadable</span>' in html


def test_a_malformed_level_gate_file_still_stops_shipping(tmp_path, fresh_by_package):
    task, ev = certified(tmp_path, L4)
    (ev / "G10.json").write_text('{"pass": tr')
    errors = []
    report.write(tmp_path / "tasks", tmp_path / "ev", tmp_path / "r", tmp_path / "c", errors)
    assert errors and "No card" in (ev / "card.html").read_text()

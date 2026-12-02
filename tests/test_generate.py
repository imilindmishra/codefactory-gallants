"""generate's orchestration: rejection paths, repair rounds and the ledger (stages stubbed).
The real end-to-end run through Harbor is `factory generate --scripted ...` (minutes long)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.agents.runner import CacheMiss, ScriptedRunner
from factory.stages import generate

CARD = {"id": "card-01", "title": "Widget borders", "touched_symbols": ["pkg.core.run"]}
SPEC_OK = {
    "ok": True,
    "instruction": "# T\n",
    "problems": [],
    "requirements": [{"id": "R1", "tag": "NEW", "text": "x"}],
}


def gate(passed):
    return {
        "gate": "G2",
        "pass": passed,
        "checks": {"reward_is_zero": {"pass": passed, "detail": 0.5}},
    }


@pytest.fixture
def stubbed(tmp_path, monkeypatch):
    """Every external step replaced; tests override the stage they exercise."""
    g = generate
    monkeypatch.setattr(
        g.environment,
        "load_config",
        lambda root: {
            "environment": {"workdir": "/app"},
            "solve": {"max_superseded": 10},
            "repo": {"base_commit": "a" * 40},
        },
    )
    monkeypatch.setattr(
        g.environment,
        "load_adapter",
        lambda config: SimpleNamespace(
            SOURCE_DIR="src/pkg",
            PACKAGE="pkg",
            TESTS_DIR="tests",
            TEST_CONFIG="pyproject.toml",
            DOC_PATHS=("docs",),
        ),
    )
    monkeypatch.setattr(g.environment, "ensure_images", lambda root: ("img", "val"))
    monkeypatch.setattr(g.environment, "export_files", lambda *a: {"pyproject.toml": b""})
    monkeypatch.setattr(g.packager, "pristine_inputs", lambda raw, adapter: (b"", b""))
    monkeypatch.setattr(g.solve, "stable_ids", lambda root: ["tests/test_a.py::test_old"])
    monkeypatch.setattr(
        g.propose,
        "propose",
        lambda *a: {
            "cards": [CARD],
            "rejected": [{"card": {}, "reasons": ["missing title"]}],
            "parse_error": None,
            "enough": False,
        },
    )
    monkeypatch.setattr(g.novelty, "upstream_sources", lambda *a: ({}, {}))
    monkeypatch.setattr(g.novelty, "known_names", lambda raw, adapter: set())
    monkeypatch.setattr(
        g.novelty,
        "verdict",
        lambda card, s, known: {"rejected": False, "verdict": "novel", "rank": 0, "hits": {}},
    )
    monkeypatch.setattr(g.spec, "write_spec", lambda *a: SPEC_OK)
    monkeypatch.setattr(
        g.solve,
        "solve",
        lambda *a, **k: {
            "ok": True,
            "patch": "diff",
            "changed": {},
            "superseded": {},
            "attempts": [],
        },
    )
    monkeypatch.setattr(
        g.testgen,
        "write_tests",
        lambda *a: {
            "ok": True,
            "files": {"tests/test_f.py": "x"},
            "fail_to_pass": ["tests/test_f.py::t"],
            "pass_to_pass": [],
            "attempts": [],
        },
    )
    packaged = []

    def package(spec, out_dir, **k):
        packaged.append(spec)
        task = out_dir / spec.task_id
        task.mkdir(parents=True, exist_ok=True)
        return task

    monkeypatch.setattr(g.packager, "package", package)
    reports = tmp_path / "reports"

    def run(**kw):
        return generate.generate(
            tmp_path,
            None,
            tasks=1,
            out_dir=tmp_path / "out",
            evidence_dir=tmp_path / "ev",
            reports_dir=reports,
            **kw,
        )

    return SimpleNamespace(
        run=run, reports=reports, packaged=packaged, tmp=tmp_path, monkeypatch=monkeypatch
    )


def test_passing_candidate_ships_and_the_funnel_counts_every_stage(stubbed):
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    out = stubbed.run()
    assert out["shipped"] == ["widget-borders"]
    funnel = json.loads((stubbed.reports / "funnel.json").read_text())
    assert funnel["passed"]["gates"] == 1 and funnel["rejected"]["valid_card"] == 1
    assert stubbed.packaged[0].pass_to_pass == ["tests/test_a.py::test_old"]


def test_gate_failure_is_repaired_then_ships(stubbed):
    results = iter([([gate(False)], []), ([gate(True)], [])])
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: next(results))
    stubbed.monkeypatch.setattr(
        generate.repair,
        "repair",
        lambda *a, **k: {
            "ok": True,
            "state": {
                "instruction": "# T\n",
                "requirements": [],
                "src": {},
                "tests": {"tests/test_f.py": "y"},
            },
            "patch": "diff2",
            "fail_to_pass": ["tests/test_f.py::t"],
            "pass_to_pass": [],
        },
    )
    out = stubbed.run()
    assert out["shipped"] == ["widget-borders"] and out["funnel"]["repair_rounds"] == 1
    assert stubbed.packaged[-1].solution_patch == "diff2"


def test_still_failing_after_two_repairs_is_rejected_with_its_gate_report(stubbed):
    rounds = []
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(False)], []))
    stubbed.monkeypatch.setattr(
        generate.repair,
        "repair",
        lambda *a, round_no, **k: (
            rounds.append(round_no)
            or {
                "ok": True,
                "state": {"instruction": "", "requirements": [], "src": {}, "tests": {}},
                "patch": "d",
                "fail_to_pass": [],
                "pass_to_pass": [],
            }
        ),
    )
    out = stubbed.run()
    assert out["shipped"] == [] and rounds == [1, 2] and len(stubbed.packaged) == 3
    log = json.loads((stubbed.reports / "rejections.json").read_text())
    gates_rejection = next(e for e in log if e["stage"] == "gates")
    assert gates_rejection["reasons"] == ["G2 reward_is_zero"]
    assert gates_rejection["gate_report"][0]["gate"] == "G2"
    assert not (stubbed.tmp / "out" / "widget-borders").exists()  # never left as shippable


@pytest.mark.parametrize(
    ("stage", "stub", "reason"),
    [
        (
            "spec",
            lambda *a: {"ok": False, "problems": ["no NEW requirement"]},
            "no NEW requirement",
        ),
        (
            "solve",
            lambda *a, **k: {"ok": False, "attempts": [{"edit_error": "matches 0 times"}]},
            "matches 0 times",
        ),
        (
            "testgen",
            lambda *a: {"ok": False, "attempts": [{"problems": ["no property test"]}]},
            "no property test",
        ),
    ],
    ids=["spec", "solver", "tests"],
)
def test_stage_failure_rejects_the_candidate_with_its_reason(stubbed, stage, stub, reason):
    target = {
        "spec": (generate.spec, "write_spec"),
        "solve": (generate.solve, "solve"),
        "testgen": (generate.testgen, "write_tests"),
    }[stage]
    stubbed.monkeypatch.setattr(*target, stub)
    out = stubbed.run()
    log = json.loads((stubbed.reports / "rejections.json").read_text())
    assert out["shipped"] == [] and any(reason in r for e in log for r in e["reasons"])


def test_changed_requirement_lets_existing_tests_move_to_superseded(stubbed):
    changed = {**SPEC_OK, "requirements": [{"id": "R1", "tag": "CHANGED", "text": "x"}]}
    stubbed.monkeypatch.setattr(generate.spec, "write_spec", lambda *a: changed)
    seen = {}

    def solver(*a, max_superseded):
        seen["max"] = max_superseded
        return {
            "ok": True,
            "patch": "d",
            "changed": {},
            "attempts": [],
            "superseded": {"tests/test_a.py::test_old": "assert 'a' == 'b'"},
        }

    stubbed.monkeypatch.setattr(generate.solve, "solve", solver)
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    stubbed.run()
    spec = stubbed.packaged[0]
    assert seen["max"] == 10 and spec.pass_to_pass == []
    assert spec.superseded == {
        "tests/test_a.py::test_old": f"{generate.SUPERSEDED_REASON}: assert 'a' == 'b'"
    }


def test_repair_is_checked_against_stable_minus_superseded(stubbed):
    changed = {**SPEC_OK, "requirements": [{"id": "R1", "tag": "CHANGED", "text": "x"}]}
    stubbed.monkeypatch.setattr(generate.spec, "write_spec", lambda *a: changed)
    stubbed.monkeypatch.setattr(
        generate.solve,
        "solve",
        lambda *a, **k: {
            "ok": True,
            "patch": "d",
            "changed": {},
            "attempts": [],
            "superseded": {"tests/test_a.py::test_old": "assert 1 == 2"},
        },
    )
    results = iter([([gate(False)], []), ([gate(True)], [])])
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: next(results))
    seen = {}

    def fake_repair(*a, stable, **k):
        seen["stable"] = stable
        state = {"instruction": "", "requirements": [], "src": {}, "tests": {}}
        return {"ok": True, "state": state, "patch": "d2", "fail_to_pass": [], "pass_to_pass": []}

    stubbed.monkeypatch.setattr(generate.repair, "repair", fake_repair)
    stubbed.run()
    assert seen["stable"] == []  # the only stable test was superseded


def test_slug_is_unique():
    taken = set()
    assert [generate.slug(t, taken) for t in ("A b!", "a-B", "")] == ["a-b", "a-b-2", "task"]


def test_scripted_runner_plays_back_in_order_then_stops():
    runner = ScriptedRunner({"spec": ["one", "two"]})
    assert [runner.run("spec", []).text for _ in range(2)] == ["one", "two"]
    with pytest.raises(CacheMiss):
        runner.run("spec", [])
    assert runner.run.__self__ is runner and ScriptedRunner({}).replies == {}


def test_golden_replies_fixture_is_complete():
    replies = json.loads(
        (Path(__file__).parent / "fixtures" / "pipeline" / "golden_replies.json").read_text()
    )
    assert set(replies) == {"propose", "spec", "solver_a", "testgen_b"}


def test_aborted_run_still_writes_its_ledger_with_the_reason(stubbed):
    from factory.agents.runner import BudgetExceeded

    def boom(*a):
        raise BudgetExceeded("spent 25.00 + this call up to 1.00 exceeds 25.00 USD")

    stubbed.monkeypatch.setattr(generate.spec, "write_spec", boom)
    with pytest.raises(BudgetExceeded):
        stubbed.run()
    funnel = json.loads((stubbed.reports / "funnel.json").read_text())
    assert funnel["aborted"].startswith("BudgetExceeded: spent 25.00")
    assert funnel["passed"]["novel"] == 1  # work done before the stop is kept


def test_packages_and_ledger_carry_the_runner_kind(stubbed):
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    runner = ScriptedRunner({})
    generate.generate(
        stubbed.tmp,
        runner,
        tasks=1,
        out_dir=stubbed.tmp / "out",
        evidence_dir=stubbed.tmp / "ev",
        reports_dir=stubbed.reports,
    )
    assert stubbed.packaged[0].generated_by == "scripted"
    assert json.loads((stubbed.reports / "funnel.json").read_text())["runner"] == "scripted"


@pytest.mark.parametrize(
    ("given", "result"),
    [
        (
            (Path("output/tasks"), Path("output/evidence"), Path("reports")),
            (
                Path("build/scripted/tasks"),
                Path("build/scripted/evidence"),
                Path("build/scripted/reports"),
            ),
        ),
        (
            (Path("build/a"), Path("build/b"), Path("build/c")),
            (Path("build/a"), Path("build/b"), Path("build/c")),
        ),
        ((Path("build/a"), Path("output/evidence"), Path("reports/other")), None),
        ((Path("build/../output/tasks"), Path("build/b"), Path("build/c")), None),
        (
            (
                Path("build/t"),
                Path("reports/scripted_demo/evidence"),
                Path("reports/scripted_demo"),
            ),
            (
                Path("build/t"),
                Path("reports/scripted_demo/evidence"),
                Path("reports/scripted_demo"),
            ),
        ),
    ],
    ids=[
        "defaults-move-to-build",
        "build-paths-kept",
        "real-reports-refused",
        "escape-refused",
        "labelled-scripted-folder",
    ],
)
def test_scripted_runs_write_only_under_build(tmp_path, given, result):
    from factory.cli import UsageError, _scripted_paths

    if result is None:
        with pytest.raises(UsageError, match="must stay under build/ or a scripted"):
            _scripted_paths(tmp_path, *given)
    else:
        assert _scripted_paths(tmp_path, *given) == result

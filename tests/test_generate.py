"""generate's orchestration: rejection paths, repair rounds and the ledger (stages stubbed).
The real end-to-end run through Harbor is `factory generate --scripted ...` (minutes long)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.agents.runner import CacheMiss, ScriptedRunner
from factory.gates import trace
from factory.gates.levels import certify as real_certify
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

    def ships(*args, **kwargs):
        card, task, ledger = args[4], args[7], args[-1]
        ledger.passed(card["id"], "gates", task=task.name, level="L4")
        return True

    monkeypatch.setattr(g, "_upper_levels", ships)  # tested on its own below
    monkeypatch.setattr(
        g.select,
        "run",
        lambda tasks, *a, **k: {
            "selected": [t.name for t in tasks],
            "rejected": {},
            "enough": len(tasks) >= k["k"],
        },
    )  # the selector is tested on its own (test_select.py)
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
    assert funnel["started"] <= funnel["finished"]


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
    assert set(replies) == {
        "propose", "spec", "solver_a", "testgen_b", "wrong_impl", "solver_c", "mutant",
        "triage_a", "triage_b",
    }  # fmt: skip
    # Every semantic mutant is triaged by both models when it is made (7.5b).
    assert (
        len(replies["triage_a"])
        == len(replies["triage_b"])
        == replies["mutant"][0].count("MUTANT:")
    )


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


# -- after G1-G3: wrong patches, G4-G7, hardening, certificate -------------------------------
@pytest.fixture
def upper(tmp_path, monkeypatch):
    """Arguments for generate._upper_levels with every external step stubbed."""
    from factory.evidence.ledger import Ledger
    from factory.packager import TaskSpec

    g = generate
    evidence = tmp_path / "ev"
    task = tmp_path / "out" / "widget-borders"
    task.mkdir(parents=True)
    monkeypatch.setattr(g, "_g8_step", lambda *a: (a[7], a[-1], a[6]))  # tested on its own (7.1b)
    g9_steps = []
    monkeypatch.setattr(g, "_g9_step", lambda *a: g9_steps.append(a[6]) or (a[6], a[-1]))
    wrong_rounds = []
    monkeypatch.setattr(
        g.wrong, "make", lambda *a: wrong_rounds.append(a[3]) or {"R1": {"ok": True}}
    )
    semantic_made = []
    monkeypatch.setattr(g.semantic, "make", lambda *a: semantic_made.append(a[4]) or {})
    survivors = {"n": 1, "family": "constant_swap"}

    def validate(root, task_dir, gates, evidence_dir):
        survivor = survivors["n"] > 0 and "G7" in gates
        if survivor:
            mutants = [
                {
                    "killed": False,
                    "equivalent": None,
                    "family": survivors["family"],
                    "path": "src/m.py",
                    "line": 1,
                    "original": "1",
                    "mutated": "2",
                }
            ]
        else:
            mutants = [{"killed": True, "equivalent": None}]
        (evidence / task_dir.name).mkdir(parents=True, exist_ok=True)
        (evidence / task_dir.name / "G7_mutants.json").write_text(json.dumps({"mutants": mutants}))
        ok = {n: not (n == "G7" and survivor) for n in gates}
        return [
            {"gate": n, "pass": ok[n], "checks": {"c": {"pass": ok[n], "detail": ""}}}
            for n in gates
        ], []

    monkeypatch.setattr(g.gates_core, "validate", validate)
    hardened = []

    def harden(*a, **k):
        hardened.append(a[4])
        survivors["n"] = 0
        return {
            "ok": True,
            "tests": {"tests/test_f.py": "x", "tests/test_h.py": "y"},
            "fail_to_pass": ["tests/test_f.py::t", "tests/test_h.py::t"],
            "pass_to_pass": [],
        }

    monkeypatch.setattr(g.harden, "harden", harden)
    packaged = []

    def package(spec, out_dir, **k):
        packaged.append(spec)
        return task

    monkeypatch.setattr(g.packager, "package", package)
    level = {"value": "L4", "ships": True}
    monkeypatch.setattr(
        g.levels, "certify", lambda t, e: {"level": level["value"], "ships": level["ships"]}
    )
    ledger = Ledger(tmp_path / "reports")
    spec = TaskSpec(
        task_id="widget-borders",
        description="d",
        instruction="i",
        solution_patch="p",
        feature_tests={},
        fail_to_pass=[],
        pass_to_pass=[],
    )

    def call(**kw):
        return g._upper_levels(
            tmp_path,
            None,
            {},
            None,
            {"id": "card-01"},
            {"tests": {}, "instruction": "i", "requirements": []},
            spec,
            task,
            tmp_path / "out",
            evidence,
            {},
            set(),
            "img",
            ["tests/test_a.py::test_old"],
            b"",
            b"",
            ledger,
            **kw,
        )

    return SimpleNamespace(
        g9_steps=g9_steps,
        semantic_made=semantic_made,
        evidence=evidence,
        wrong_rounds=wrong_rounds,
        call=call,
        survivors=survivors,
        hardened=hardened,
        packaged=packaged,
        level=level,
        ledger=ledger,
        task=task,
    )


def test_survivors_are_hardened_then_the_task_ships_at_l4(upper):
    assert upper.call() is True
    assert len(upper.wrong_rounds) == 2  # wrong patches made again after hardening (4.25)
    assert len(upper.hardened) == 1 and upper.hardened[0][0]["original"] == "1"
    spec = upper.packaged[0]
    assert spec.fail_to_pass == ["tests/test_f.py::t", "tests/test_h.py::t"]
    assert spec.pass_to_pass == ["tests/test_a.py::test_old"]
    assert upper.ledger.funnel()["passed"]["gates"] == 1


def test_semantic_mutants_are_made_once_and_a_semantic_survivor_goes_to_agent_b(upper):
    """7.5b: made before the first G7, kept across hardening rounds; G7 reports them as its own
    survivors, so the hardening loop treats them like AST survivors."""
    upper.survivors["family"] = "semantic"
    assert upper.call() is True
    assert upper.semantic_made == [upper.evidence / "widget-borders" / "semantic"]
    assert upper.hardened[0][0]["family"] == "semantic"


def test_no_survivors_ships_without_hardening(upper):
    upper.survivors["n"] = 0
    assert upper.call() is True and upper.hardened == [] and upper.packaged == []
    assert len(upper.wrong_rounds) == 1


def test_below_l4_is_rejected_and_the_package_removed(upper):
    upper.survivors["n"] = 0
    upper.level.update(value="L3", ships=False)
    assert upper.call() is False
    rejection = upper.ledger.rejections()[0]
    assert rejection["reasons"][0] == "level L3 is below L4"
    assert not upper.task.exists()


def test_failed_hardening_is_recorded(upper, monkeypatch):
    monkeypatch.setattr(
        generate.harden,
        "harden",
        lambda *a, **k: {"ok": False, "problems": ["no FILE blocks found"]},
    )
    upper.level.update(value="L3", ships=False)
    assert upper.call() is False
    reasons = [r for e in upper.ledger.rejections() for r in e["reasons"]]
    assert "hardening failed" in reasons and "no FILE blocks found" in reasons


def test_hardening_reruns_g4_to_g7_on_the_new_package_with_real_provenance(upper, monkeypatch):
    """M4 review 1: re-packaging makes the old G4-G7 files stale. The loop must rerun them on
    the new package, not stop on that staleness (the old fake validate always said stale=[])."""
    from factory.evidence import provenance

    monkeypatch.setattr(generate.levels, "certify", real_certify)
    (upper.task / "task.toml").write_text("[metadata]\n")
    runs = []

    def validate(root, task_dir, gates, evidence_dir):
        runs.append(list(gates))
        ev = evidence_dir / task_dir.name
        ev.mkdir(parents=True, exist_ok=True)
        prov = {
            "package_sha256": provenance.tree_sha256(task_dir),
            "factory_source_sha256": provenance.source_sha256(),
            "factory_commit": "c" * 40,
        }
        survivor = upper.survivors["n"] > 0
        killed = [{"killed": not survivor, "equivalent": None, "family": "f", "path": "p",
                   "line": 1, "original": "1", "mutated": "2"}]  # fmt: skip
        if "G7" in gates:
            (ev / "G7_mutants.json").write_text(json.dumps({"provenance": prov, "mutants": killed}))
        results = []
        for n in gates:
            ok = not (n == "G7" and survivor)
            result = {"gate": n, "pass": ok, "checks": {"c": {"pass": ok, "detail": ""}}}
            gate_prov = prov
            if n == "G5":
                gate_prov = prov | {"inputs": provenance.input_hashes(ev, trace.INPUTS)}
            (ev / f"{n}.json").write_text(json.dumps(result | {"provenance": gate_prov}))
            results.append(result)
        return results, provenance.stale_evidence(task_dir, ev)

    def package(spec, out_dir, **k):
        upper.packaged.append(spec)
        (upper.task / "tests").mkdir(exist_ok=True)
        (upper.task / "tests" / "test_h.py").write_text("y")  # the package's content changes
        return upper.task

    monkeypatch.setattr(generate.gates_core, "validate", validate)
    monkeypatch.setattr(generate.packager, "package", package)
    assert upper.call() is True
    assert runs == [["G4", "G5", "G6", "G7"], ["G1", "G2", "G3"], ["G4", "G5", "G6", "G7"]]
    cert = json.loads((upper.task.parent.parent / "ev" / upper.task.name / "certificate.json")
                      .read_text())  # fmt: skip
    assert cert["level"] == "L4" and not any(g["stale"] for g in cert["gates"].values())
    kept = upper.task.parent.parent / "ev" / upper.task.name / "hardening" / "round-1"
    survivors = json.loads((kept / "G7_mutants.json").read_text())["mutants"]
    assert [m["killed"] for m in survivors] == [False] and (kept / "G7.json").exists()


def test_hardening_fixture_has_a_reply_for_every_role_and_round():
    replies = json.loads(
        (Path(__file__).parent / "fixtures" / "pipeline" / "hardening_replies.json").read_text()
    )
    assert {k: len(v) for k, v in replies.items()} == {
        "propose": 1, "spec": 1, "solver_a": 1, "testgen_b": 2, "wrong_impl": 4, "solver_c": 1,
        "mutant": 1, "triage_a": 2, "triage_b": 2,
    }  # fmt: skip


def test_a_run_records_every_llm_cache_entry_it_read(tmp_path):
    """M4 review 5, suspicion 5 (4.28): which replay data the results rest on, with hashes."""
    from factory.agents import runner as ar
    from factory.environment import load_config

    config = load_config(Path(__file__).resolve().parent.parent)
    fixtures = tmp_path / "cache" / "llm"
    msgs = [{"role": "user", "content": "hello"}]
    entry = ar.record_fixture(fixtures, config, "testgen_b", msgs, "reply")
    run = ar.FakeAgentRunner(tmp_path, config, fixtures)
    assert run.run("testgen_b", msgs).text == "reply"
    assert run.used == [entry]
    generate._write_cache_used(tmp_path, run, tmp_path / "reports")
    used = json.loads((tmp_path / "reports" / "cache_used.json").read_text())
    assert list(used) == [entry.relative_to(tmp_path).as_posix()]
    assert len(used[entry.relative_to(tmp_path).as_posix()]) == 64
    generate._write_cache_used(tmp_path, ScriptedRunner({}), tmp_path / "other")
    assert not (tmp_path / "other").exists()  # scripted runs use no cache


def test_weak_test_functions_go_to_test_repair_not_hardening(upper, monkeypatch, tmp_path):
    """M4 review 5, suspicion 6 (4.29): hardening only adds tests; a weak function must be
    rewritten, so a failed stub check sends the tests to test repair."""
    rounds = {"n": 0}
    ev = tmp_path / "ev" / upper.task.name

    def make(*a):
        (ev / "wrong").mkdir(parents=True, exist_ok=True)
        (ev / "wrong" / "wrong.json").write_text(json.dumps({"round": rounds["n"]}))
        return {"R1": {"ok": True}}

    def validate(root, task_dir, gates, evidence_dir):
        weak = rounds["n"] == 0 and "G7" in gates
        if "G7" in gates:
            rounds["n"] += 1
            ev.mkdir(parents=True, exist_ok=True)
            (ev / "G7_mutants.json").write_text(json.dumps({"mutants": []}))
        out = []
        for n in gates:
            checks = {"c": {"pass": True, "detail": ""}}
            if n == "G7":
                checks[generate.STUB_CHECK] = {"pass": not weak, "detail": {"R1": ["t::w"]}}
            out.append(
                {"gate": n, "pass": all(c["pass"] for c in checks.values()), "checks": checks}
            )
        return out, []

    repaired = []

    def fake_repair(runner, config, adapter, state, results, **k):
        repaired.append([name for r in results for name, c in r["checks"].items() if not c["pass"]])
        return {
            "ok": True,
            "state": {**state, "tests": {"tests/test_f.py": "rewritten"}},
            "patch": "p",
            "fail_to_pass": ["tests/test_f.py::test_r1_strong"],
            "pass_to_pass": [],
        }

    monkeypatch.setattr(generate.wrong, "make", make)
    monkeypatch.setattr(generate.gates_core, "validate", validate)
    monkeypatch.setattr(generate.repair, "repair", fake_repair)
    assert upper.call() is True
    assert repaired == [[generate.STUB_CHECK]] and upper.hardened == []
    assert upper.packaged[0].fail_to_pass == ["tests/test_f.py::test_r1_strong"]
    assert upper.ledger.funnel()["repair_rounds"] == 1  # the weak-test repair counts (7.10)
    kept = ev / "hardening" / "round-1"
    assert json.loads((kept / "wrong.json").read_text()) == {"round": 0}
    assert (kept / "G7_mutants.json").exists()


def test_a_reference_with_no_stub_mutant_is_rejected_not_repaired(upper, monkeypatch, tmp_path):
    """7.10 (M4 review 6, suspicion 2): no test rewrite can meet a stub check that has no stub
    mutant to fail, so the card is rejected with that reason and repair is never called."""
    ev = tmp_path / "ev" / upper.task.name

    def validate(root, task_dir, gates, evidence_dir):
        if "G7" in gates:
            ev.mkdir(parents=True, exist_ok=True)
            (ev / "G7_mutants.json").write_text(json.dumps({"mutants": []}))
        out = []
        for n in gates:
            checks = {"c": {"pass": True, "detail": ""}}
            if n == "G7":
                checks[generate.STUB_CHECK] = {"pass": False, "detail": {"no_stub_mutants": True}}
            out.append(
                {"gate": n, "pass": all(c["pass"] for c in checks.values()), "checks": checks}
            )
        return out, []

    called = []
    monkeypatch.setattr(generate.gates_core, "validate", validate)
    monkeypatch.setattr(generate.repair, "repair", lambda *a, **k: called.append(1))
    upper.level.update(value="L3", ships=False)
    assert upper.call() is False and called == [] and upper.packaged == []
    reasons = [r for e in upper.ledger.rejections() for r in e["reasons"]]
    assert "the reference has no stub mutant; the stub check cannot be met" in reasons
    assert upper.ledger.funnel()["repair_rounds"] == 0


def test_weak_test_repair_never_sees_survivor_diffs(upper, monkeypatch, tmp_path):
    """7.9 (M4 review 6: 2): test repair never sees the reference source, so when the kill-rate
    check fails alongside the stub check, only the stub check reaches it."""
    ev = tmp_path / "ev" / upper.task.name
    rounds = {"n": 0}
    REFERENCE_LINE = "return self.output.splitlines()"

    def validate(root, task_dir, gates, evidence_dir):
        weak = rounds["n"] == 0 and "G7" in gates
        if "G7" in gates:
            rounds["n"] += 1
            ev.mkdir(parents=True, exist_ok=True)
            (ev / "G7_mutants.json").write_text(json.dumps({"mutants": []}))
        out = []
        for n in gates:
            checks = {"c": {"pass": True, "detail": ""}}
            if n == "G7":
                checks[generate.STUB_CHECK] = {"pass": not weak, "detail": {"R1": ["t::w"]}}
                survivor = {"id": "m1", "diff": f"-    {REFERENCE_LINE}\n+    return []"}
                checks["triaged_kill_rate_meets_threshold"] = {
                    "pass": not weak, "detail": {"survivors": [survivor]},
                }  # fmt: skip
            out.append(
                {"gate": n, "pass": all(c["pass"] for c in checks.values()), "checks": checks}
            )
        return out, []

    seen = []

    def fake_repair(runner, config, adapter, state, results, **k):
        seen.append(json.dumps(results))
        return {
            "ok": True,
            "state": {**state, "tests": {"tests/test_f.py": "rewritten"}},
            "patch": "p",
            "fail_to_pass": ["tests/test_f.py::test_r1_strong"],
            "pass_to_pass": [],
        }

    monkeypatch.setattr(generate.gates_core, "validate", validate)
    monkeypatch.setattr(generate.repair, "repair", fake_repair)
    assert upper.call() is True
    assert len(seen) == 1 and generate.STUB_CHECK in seen[0]
    assert REFERENCE_LINE not in seen[0] and "survivors" not in seen[0]


def test_a_short_selection_is_not_ok_and_unselected_packages_are_removed(stubbed):
    """M5 review 1 (5.4): only a selection ships; generate is OK only when it is full."""
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    stubbed.monkeypatch.setattr(
        generate.select,
        "run",
        lambda tasks, *a, **k: {
            "selected": [],
            "rejected": {t.name: ["subsystem 'x' is taken by y"] for t in tasks},
            "enough": False,
        },
    )
    out = stubbed.run()
    assert out["shipped"] == [] and not out["enough"] and out["built"]
    assert not (stubbed.tmp / "out" / out["built"][0]).exists()
    rejected = [e for e in json.loads((stubbed.reports / "rejections.json").read_text())
                if e["stage"] == "selected"]  # fmt: skip
    assert rejected and "subsystem 'x' is taken by y" in rejected[0]["reasons"]
    assert json.loads((stubbed.reports / "selection.json").read_text())["enough"] is False


def test_an_aborted_run_still_selects_and_removes_unselected_packages(stubbed):
    """M5 review 2, suspicion 5 (5.10): a crash after a package shipped must not leave an
    unselected package in the output."""
    second = {**CARD, "id": "card-02", "title": "Second card"}
    stubbed.monkeypatch.setattr(
        generate.propose,
        "propose",
        lambda *a: {"cards": [CARD, second], "rejected": [], "parse_error": None, "enough": False},
    )
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    calls = {"n": 0}
    real_spec = generate.spec.write_spec

    def spec_then_crash(*a):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("budget stop")
        return real_spec(*a)

    stubbed.monkeypatch.setattr(generate.spec, "write_spec", spec_then_crash)
    seen = []
    stubbed.monkeypatch.setattr(
        generate.select,
        "run",
        lambda tasks, base, *a, **k: (
            seen.append(sorted(base))
            or {"selected": [], "rejected": {t.name: ["short"] for t in tasks}, "enough": False}
        ),
    )
    with pytest.raises(RuntimeError, match="budget stop"):
        generate.generate(
            stubbed.tmp,
            None,
            tasks=2,
            out_dir=stubbed.tmp / "out",
            evidence_dir=stubbed.tmp / "ev",
            reports_dir=stubbed.reports,
        )
    assert not any((stubbed.tmp / "out").iterdir())  # the shipped one was not selected: removed
    assert (stubbed.reports / "selection.json").exists()
    assert seen == [[]]  # the selector got source files only (pyproject.toml is not source)


# -- 7.1b: G8 after a task ships at L4 -------------------------------------------------------
@pytest.fixture
def g8(tmp_path, monkeypatch):
    """Arguments for generate._g8_step with packaging, gates and agent C stubbed."""
    from factory.evidence.ledger import Ledger
    from factory.gates import independent
    from factory.packager import TaskSpec

    g = generate
    out = tmp_path / "out"
    calls = {"packaged": [], "validated": [], "g8": [], "repair": [], "spec": []}
    outcomes = []  # one G8 result per run, in order
    level_of = {}  # instruction or tests marker -> level after certify

    def package(spec, out_dir, **k):
        calls["packaged"].append(spec)
        task = out_dir / spec.task_id
        task.mkdir(parents=True, exist_ok=True)
        (task / "marker").write_text(spec.instruction + "|" + str(sorted(spec.feature_tests)))
        return task

    def certify(task, ev):
        marker = (task / "marker").read_text() if (task / "marker").exists() else "orig"
        lvl = level_of.get(marker, "L4")
        return {"level": lvl, "ships": int(lvl[1:]) >= 4}

    monkeypatch.setattr(g.packager, "package", package)
    monkeypatch.setattr(
        g.gates_core,
        "validate",
        lambda root, t, gates, ev: calls["validated"].append(gates) or ([], []),
    )
    monkeypatch.setattr(g.levels, "certify", certify)
    monkeypatch.setattr(independent, "tools", lambda *a: (None, None))
    monkeypatch.setattr(independent, "write", lambda *a: {})
    monkeypatch.setattr(independent, "run", lambda *a: calls["g8"].append(1) or outcomes.pop(0))

    def spec_repair(runner, instruction, result):
        calls["spec"].append(instruction)
        return {"ok": True, "instruction": "clearer", "problems": []}

    def fake_repair(runner, config, adapter, state, results, **k):
        calls["repair"].append(results)
        return {
            "ok": True,
            "state": {**state, "tests": {"tests/test_f.py": "relaxed"}},
            "patch": "p",
            "fail_to_pass": ["tests/test_f.py::test_r1_a"],
            "pass_to_pass": [],
        }

    monkeypatch.setattr(independent, "spec_repair", spec_repair)
    monkeypatch.setattr(g.repair, "repair", fake_repair)
    spec = TaskSpec(
        "t", "d", "orig", "p", {"tests/test_f.py": "strict"}, ["tests/test_f.py::test_r1_a"], []
    )
    task = package(spec, out)
    calls["packaged"].clear()

    def call():
        return g._g8_step(
            tmp_path, "runner", {"environment": {"workdir": "/app"}},
            SimpleNamespace(SOURCE_DIR="src/pkg"), {"id": "c1"},
            {"instruction": "orig", "tests": {"tests/test_f.py": "strict"}}, spec, task, out,
            tmp_path / "ev", {}, set(), "img", ["tests/test_a.py::test_old"], b"", b"",
            Ledger(tmp_path / "reports"), {"level": "L4", "ships": True},
        )  # fmt: skip

    return SimpleNamespace(call=call, calls=calls, outcomes=outcomes, level_of=level_of)


def failed_with(cls):
    return {"passed": False, "attempts": [{"failing": ["t::x: boom"]}],
            "classification": {"class": cls, "reason": "r"}}  # fmt: skip


def test_g8_pass_keeps_the_task_without_repair(g8):
    g8.outcomes.append({"passed": True, "attempts": [{"reward": 1.0}]})
    task, cert, spec = g8.call()
    assert g8.calls["spec"] == g8.calls["repair"] == g8.calls["packaged"] == []
    assert cert["ships"]


def test_an_ambiguous_spec_is_rewritten_and_regated(g8):
    g8.outcomes += [failed_with("ambiguous_spec"), {"passed": True, "attempts": []}]
    g8.level_of["clearer|['tests/test_f.py']"] = "L5"
    task, cert, spec = g8.call()
    assert g8.calls["spec"] == ["orig"] and g8.calls["packaged"][0].instruction == "clearer"
    assert g8.calls["validated"] == [["G1", "G2", "G3", "G4", "G5", "G6", "G7"]]
    assert len(g8.calls["g8"]) == 2 and cert["level"] == "L5" and spec.instruction == "clearer"


def test_an_over_strict_test_goes_to_test_repair_with_only_the_g8_check(g8):
    g8.outcomes += [failed_with("over_strict_test"), {"passed": True, "attempts": []}]
    task, cert, spec = g8.call()
    (results,) = g8.calls["repair"]
    assert [r["gate"] for r in results] == ["G8"]
    assert list(results[0]["checks"]) == ["over_strict_test"]
    assert "patch" not in str(results[0]["checks"]["over_strict_test"]["detail"])  # never C's patch
    assert g8.calls["packaged"][0].feature_tests == {"tests/test_f.py": "relaxed"}
    assert g8.calls["packaged"][0].pass_to_pass == ["tests/test_a.py::test_old"]
    assert spec == g8.calls["packaged"][0]


def test_a_solver_error_keeps_the_l4_task_unrepaired(g8):
    g8.outcomes.append(failed_with("solver_error"))
    task, cert, spec = g8.call()
    assert g8.calls["spec"] == g8.calls["repair"] == [] and cert["ships"]


def test_a_repair_that_breaks_the_task_restores_the_original(g8):
    g8.outcomes += [failed_with("ambiguous_spec"), failed_with("solver_error")]
    g8.level_of["clearer|['tests/test_f.py']"] = "L1"  # the rewrite broke G2, say
    task, cert, spec = g8.call()
    instructions = [s.instruction for s in g8.calls["packaged"]]
    assert instructions == ["clearer", "orig"]  # repaired, then the original rebuilt
    assert cert["ships"] and cert["level"] == "L4" and spec.instruction == "orig"


def test_a_crash_inside_the_upper_gates_leaves_no_package_behind(stubbed):
    """7.12 (M5 review 3: 2): the reviewer's leftover test. The package being gated when the
    run crashed is removed, so out/ is empty."""

    def crash(*a, **k):
        raise RuntimeError("docker died in G6")

    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    stubbed.monkeypatch.setattr(generate, "_upper_levels", crash)
    with pytest.raises(RuntimeError, match="docker died"):
        stubbed.run()
    assert stubbed.packaged and list((stubbed.tmp / "out").iterdir()) == []


def test_a_failed_selection_keeps_the_first_abort_reason_and_rejects_what_it_removes(stubbed):
    """7.12 (M5 review 3: 3): the ledger after a failed selection."""

    def broken(*a, **k):
        raise RuntimeError("selector broke")

    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    stubbed.monkeypatch.setattr(generate.select, "run", broken)
    with pytest.raises(RuntimeError, match="selector broke"):
        stubbed.run()
    funnel = json.loads((stubbed.reports / "funnel.json").read_text())
    assert funnel["aborted"].startswith("RuntimeError: selector broke; selection failed:")
    assert funnel["rejected"]["selected"] == 1 and funnel["passed"]["selected"] == 0
    rejections = json.loads((stubbed.reports / "rejections.json").read_text())
    assert any(
        r["stage"] == "selected" and "selection failed" in r["reasons"][0] for r in rejections
    )
    assert list((stubbed.tmp / "out").iterdir()) == []


def test_an_interrupted_run_skips_the_selection_and_ships_nothing(stubbed):
    """7.13 (M5 review 3, suspicion 4): Ctrl-C must not start a Docker-heavy selection in
    `finally`, and nothing the run made stays in out/."""
    calls = []

    def interrupted(*a, **k):
        calls.append(1)
        raise KeyboardInterrupt

    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    stubbed.monkeypatch.setattr(generate.select, "run", interrupted)
    with pytest.raises(KeyboardInterrupt):
        stubbed.run()
    assert calls == [1]  # only the selection the run was in; none started in `finally`
    funnel = json.loads((stubbed.reports / "funnel.json").read_text())
    assert funnel["aborted"] == "KeyboardInterrupt" and funnel["rejected"]["selected"] == 1
    assert list((stubbed.tmp / "out").iterdir()) == []


def test_packages_that_got_error_cards_are_printed_and_the_run_is_unchanged(stubbed, capsys):
    """8.14 (M8 review 2: 8): generate says which packages got error cards."""
    from factory import report

    def write(*args):
        args[4].append("widget-borders: ValueError: G3.json is not a JSON object")
        return []

    stubbed.monkeypatch.setattr(report, "write", write)
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    out = stubbed.run()
    assert out["shipped"] == ["widget-borders"]
    assert "report: error card for widget-borders: ValueError" in capsys.readouterr().out


def test_more_proposal_rounds_run_only_while_the_selection_is_short(stubbed):
    """First live five-task run: one round gave 6 novel cards of 19. A later round excludes the
    titles already proposed and its card ids cannot collide with the first round's."""
    calls = []

    def propose(runner, config, adapter, mined):
        calls.append(list(config["propose"]["excluded"]))
        card = dict(CARD, title=f"Idea {len(calls)}")
        return {"cards": [card], "rejected": [], "parse_error": None, "enough": False}

    stubbed.monkeypatch.setattr(generate.environment, "load_config", lambda root: {
        "environment": {"workdir": "/app"}, "solve": {"max_superseded": 10},
        "repo": {"base_commit": "a" * 40},
        "propose": {"rounds": 3, "excluded": ["duration"]},
    })  # fmt: skip
    stubbed.monkeypatch.setattr(generate.propose, "propose", propose)
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    stubbed.monkeypatch.setattr(
        generate.select, "run",
        lambda tasks, *a, **k: {"selected": [t.name for t in tasks], "rejected": {},
                                "enough": len(tasks) >= 2},
    )  # fmt: skip
    out, ev = stubbed.tmp / "out", stubbed.tmp / "ev"
    result = generate.generate(
        stubbed.tmp, None, tasks=2, out_dir=out, evidence_dir=ev, reports_dir=stubbed.reports
    )
    assert len(calls) == 2  # enough after round 2: no third round
    assert calls[0] == ["duration"] and calls[1] == ["duration", "Idea 1"]
    assert len(result["shipped"]) == 2 and len(set(result["shipped"])) == 2


def test_a_g6_failure_goes_to_test_repair_with_test_outcomes_only(upper, monkeypatch, tmp_path):
    """Live five-task runs: most rejections were G6 (a requirement's tests coupled to another's,
    or a wrong patch not caught). Test repair gets G6's checks and the wrong patches' test
    outcomes per requirement, never a patch."""
    ev = tmp_path / "ev" / upper.task.name
    rounds = {"n": 0}

    def make(*a):
        (ev / "wrong").mkdir(parents=True, exist_ok=True)
        (ev / "wrong" / "R2.patch").write_text("+    return SECRET_REFERENCE_EDIT\n")
        (ev / "wrong" / "wrong.json").write_text(json.dumps({"results": {
            "R1": {"ok": True, "patch_file": "R1.patch"},
            "R2": {"ok": False, "problems": ["each_wrong_patch_breaks_only_its_requirement: "
                                             "{'R2': {'t.py::test_r3_property': 'failed'}}"]},
        }}))  # fmt: skip
        return {}

    def validate(root, task_dir, gates, evidence_dir):
        coupled = rounds["n"] == 0 and "G6" in gates
        if "G7" in gates:
            rounds["n"] += 1
            ev.mkdir(parents=True, exist_ok=True)
            (ev / "G7_mutants.json").write_text(json.dumps({"mutants": []}))
        out = []
        for n in gates:
            checks = {"c": {"pass": True, "detail": ""}}
            if n == "G6":
                checks["every_new_requirement_has_a_wrong_patch"] = {"pass": not coupled,
                                                                     "detail": ["R2"]}  # fmt: skip
            out.append(
                {"gate": n, "pass": all(c["pass"] for c in checks.values()), "checks": checks}
            )
        return out, []

    seen = []

    def fake_repair(runner, config, adapter, state, results, **k):
        seen.append(json.dumps(results))
        return {
            "ok": True,
            "state": {**state, "tests": {"tests/test_f.py": "rewritten"}},
            "patch": "p",
            "fail_to_pass": ["tests/test_f.py::test_r1_strong"],
            "pass_to_pass": [],
        }

    monkeypatch.setattr(generate.wrong, "make", make)
    monkeypatch.setattr(generate.gates_core, "validate", validate)
    monkeypatch.setattr(generate.repair, "repair", fake_repair)
    assert upper.call() is True
    assert len(seen) == 1 and "every_new_requirement_has_a_wrong_patch" in seen[0]
    assert "test_r3_property" in seen[0] and "SECRET_REFERENCE_EDIT" not in seen[0]
    assert upper.hardened == [] and upper.packaged  # rewritten, re-packaged, re-gated


def test_g6_checks_route_to_test_repair_only():
    from factory.stages import repair

    g6 = {"gate": "G6", "pass": False,
          "checks": {"each_wrong_patch_breaks_only_its_requirement": {"pass": False}}}  # fmt: skip
    assert repair.needs([g6]) == (False, True)


@pytest.mark.parametrize("workers", [1, 2])
def test_parallel_workers_ship_and_log_in_rank_order(stubbed, workers):
    """`[generate] workers` runs cards in rank-order batches at the same time; the ledger and
    the shipped list come out in rank order, as a serial run writes them (a replay with the
    same worker count must make the same calls)."""
    import threading
    import time

    cards = [{**CARD, "id": f"card-0{i}", "title": f"Widget {i}"} for i in (1, 2, 3)]
    config = generate.environment.load_config(None)
    stubbed.monkeypatch.setattr(
        generate.environment,
        "load_config",
        lambda root: {**config, "generate": {"workers": workers}},
    )
    stubbed.monkeypatch.setattr(
        generate.propose,
        "propose",
        lambda *a: {"cards": cards, "rejected": [], "parse_error": None, "enough": True},
    )
    live, peak, lock = [0], [0], threading.Lock()

    def spec(runner, config, adapter, card, files):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.2 if card["id"] == "card-01" else 0.05)  # card-01 finishes last
        with lock:
            live[0] -= 1
        if card["id"] == "card-02":
            return {**SPEC_OK, "ok": False, "problems": ["no R-ids"]}
        return SPEC_OK

    stubbed.monkeypatch.setattr(generate.spec, "write_spec", spec)
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    result = generate.generate(
        stubbed.tmp,
        None,
        tasks=3,
        out_dir=stubbed.tmp / "out",
        evidence_dir=stubbed.tmp / "ev",
        reports_dir=stubbed.reports,
    )
    assert peak[0] == workers
    assert result["built"] == ["widget-1", "widget-3"]
    events = json.loads((stubbed.reports / "rejections.json").read_text())
    assert [e["card_id"] for e in events] == ["card-02"]


def test_a_timed_out_call_rejects_its_card_and_the_run_goes_on(stubbed):
    from factory.agents.runner import AgentTimeout

    cards = [{**CARD, "id": f"card-0{i}", "title": f"Widget {i}"} for i in (1, 2)]
    stubbed.monkeypatch.setattr(
        generate.propose,
        "propose",
        lambda *a: {"cards": cards, "rejected": [], "parse_error": None, "enough": True},
    )
    solve = generate.solve.solve

    def stalls_once(runner, config, adapter, instruction, card, *a, **k):
        if card["id"] == "card-01":
            raise AgentTimeout("api timed out; not retried")
        return solve(runner, config, adapter, instruction, card, *a, **k)

    stubbed.monkeypatch.setattr(generate.solve, "solve", stalls_once)
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))
    result = stubbed.run()
    assert result["built"] == ["widget-2"]
    rejected = json.loads((stubbed.reports / "rejections.json").read_text())
    assert [(e["card_id"], e["stage"]) for e in rejected] == [("card-01", "solved")]
    assert "timed out" in rejected[0]["reasons"][0]


def test_stale_files_of_later_gates_do_not_fail_the_first_gates(stubbed):
    """G4-G8 files left by an earlier run are rerun after G1-G3; counting them as G1-G3 failures
    rejected tasks that had shipped before (second live five-task run)."""
    stale = ["G4.json", "G7_mutants.json", "G8.json"]
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], stale))
    assert stubbed.run()["built"] == ["widget-borders"]
    stubbed.monkeypatch.setattr(
        generate.gates_core, "validate", lambda *a: ([gate(True)], ["G2_alone.json"])
    )
    assert stubbed.run()["built"] == []


def test_evidence_an_earlier_run_left_for_the_task_is_removed_first(stubbed):
    """Leftover wrong patches and G4-G8 files fed the next run (a stale wrong patch failed G6)."""
    old = stubbed.tmp / "ev" / "widget-borders" / "wrong"
    old.mkdir(parents=True)
    (old / "R5.patch").write_text("old")
    seen = []

    def validate(root, task, gates, evidence_dir):
        seen.append(sorted(p.name for p in (evidence_dir / task.name).rglob("*")))
        return [gate(True)], []

    stubbed.monkeypatch.setattr(generate.gates_core, "validate", validate)
    assert stubbed.run()["built"] == ["widget-borders"]
    assert seen == [[]]


def test_a_rebuild_from_a_runs_candidates_makes_only_calls_that_run_made(stubbed):
    rounds = [["Widget", "Gadget", "Widget"], ["Gizmo", "Doohickey"], ["Never"]]
    calls, failing = [], set()

    def propose(runner, config, adapter, mined):
        excluded = tuple(config["propose"].get("excluded", []))
        calls.append(("propose", excluded))
        titles = rounds[sum(c[0] == "propose" for c in calls) - 1]
        cards = [{**CARD, "id": f"card-0{i}", "title": t} for i, t in enumerate(titles, 1)]
        return {"cards": cards, "rejected": [], "parse_error": None, "enough": False}

    def write_spec(runner, config, adapter, card, files):
        calls.append(("spec", card["id"]))
        ok = card["id"] in {"card-03", "r2-card-01"} and card["id"] not in failing
        return SPEC_OK if ok else {**SPEC_OK, "ok": False, "problems": ["no R-ids"]}

    config = generate.environment.load_config(None)
    stubbed.monkeypatch.setattr(
        generate.environment, "load_config",
        lambda root: {**config, "generate": {"workers": 2}, "propose": {"rounds": 3}},
    )  # fmt: skip
    stubbed.monkeypatch.setattr(generate.propose, "propose", propose)
    stubbed.monkeypatch.setattr(generate.spec, "write_spec", write_spec)
    stubbed.monkeypatch.setattr(generate.gates_core, "validate", lambda *a: ([gate(True)], []))

    def run(only=None):
        calls.clear()
        out = generate.generate(
            stubbed.tmp, None, tasks=2, out_dir=stubbed.tmp / "out",
            evidence_dir=stubbed.tmp / "ev", reports_dir=stubbed.reports, only=only,
        )  # fmt: skip
        return out["built"], sorted(calls)

    built, recorded = run()
    assert built == ["widget-2", "gizmo"]
    rebuilt, made = run(only=set(built))
    assert rebuilt == built
    assert made == [c for c in recorded if c[0] == "propose" or c[1] in {"card-03", "r2-card-01"}]
    failing.add("card-03")
    _, made = run(only=set(built))
    assert set(made) <= set(recorded)


@pytest.fixture
def g9(tmp_path, monkeypatch):
    from factory.evidence.ledger import Ledger
    from factory.gates import ablation, independent
    from factory.packager import TaskSpec

    g = generate
    out, ev = tmp_path / "out", tmp_path / "ev"
    calls = {"packaged": [], "validated": [], "repair": [], "g8": [], "g9": []}
    needed = []
    level_of = {"orig": "L5", "clearer": "L5"}

    def package(spec, out_dir, **k):
        calls["packaged"].append(spec.instruction)
        task = out_dir / spec.task_id
        task.mkdir(parents=True, exist_ok=True)
        (task / "instruction.md").write_text(spec.instruction)
        return task

    def validate(root, task, gates, evidence_dir):
        calls["validated"].append(gates)
        (evidence_dir / task.name / "G1.json").write_text((task / "instruction.md").read_text())
        return [], []

    def ablate(runner, adapter, task, files, grade, make_patch):
        calls["g9"].append((task / "instruction.md").read_text())
        n = needed.pop(0)
        return {"requirements": {
            f"R{i}": {"graded": True, "own_tests_failed": ["t"] * (i <= n),
                      "other_tests_failed": []}
            for i in (1, 2, 3)
        }}  # fmt: skip

    def spec_repair(runner, instruction, result):
        calls["repair"].append(instruction)
        return {"ok": True, "instruction": "clearer", "problems": []}

    monkeypatch.setattr(g.packager, "package", package)
    monkeypatch.setattr(g.gates_core, "validate", validate)
    monkeypatch.setattr(
        g.levels, "certify", lambda t, e: {"level": level_of[(t / "instruction.md").read_text()]}
    )
    monkeypatch.setattr(independent, "tools", lambda *a: (None, None))
    monkeypatch.setattr(independent, "run", lambda *a: calls["g8"].append(1) or {})
    monkeypatch.setattr(independent, "write", lambda *a: {})
    monkeypatch.setattr(ablation, "run", ablate)
    monkeypatch.setattr(ablation, "write", lambda task, ev, result, kind: ablation.judge(result))
    monkeypatch.setattr(ablation, "spec_repair", spec_repair)
    spec = TaskSpec("t", "d", "orig", "p", {}, [], [])
    task = package(spec, out)
    calls["packaged"].clear()
    (ev / "t").mkdir(parents=True)
    (ev / "t" / "G1.json").write_text("orig")

    def call():
        return g._g9_step(
            tmp_path, "runner", {"environment": {"workdir": "/app"}},
            SimpleNamespace(SOURCE_DIR="src/pkg"), {"id": "c1"}, spec, task, out, ev, {}, "img",
            b"", b"", Ledger(tmp_path / "reports"), {"level": "L5"},
        )  # fmt: skip

    return SimpleNamespace(
        call=call, calls=calls, needed=needed, level_of=level_of, evidence=ev / "t"
    )


def test_g9_with_every_requirement_needed_asks_for_no_repair(g9):
    g9.needed.append(3)
    task, cert = g9.call()
    assert g9.calls["repair"] == g9.calls["packaged"] == [] and cert["level"] == "L5"


def test_a_g9_repair_is_kept_when_more_requirements_are_needed_at_the_same_level(g9):
    g9.needed += [1, 2]
    task, cert = g9.call()
    assert (task / "instruction.md").read_text() == "clearer" and cert["level"] == "L5"
    assert g9.calls["repair"] == ["orig"] and g9.calls["packaged"] == ["clearer"]
    assert g9.calls["validated"] == [["G1", "G2", "G3", "G4", "G5", "G6", "G7"]]
    assert g9.calls["g8"] == [1] and g9.calls["g9"] == ["orig", "clearer"]


@pytest.mark.parametrize(
    ("after", "level", "g9_runs"), [(1, "L5", 2), (3, "L4", 1)], ids=["no-rise", "level-lost"]
)
def test_a_g9_repair_that_does_not_help_restores_the_package_and_its_evidence(
    g9, after, level, g9_runs
):
    g9.needed += [1, after]
    g9.level_of["clearer"] = level
    task, cert = g9.call()
    assert g9.calls["packaged"] == ["clearer", "orig"] and len(g9.calls["g9"]) == g9_runs
    assert (task / "instruction.md").read_text() == "orig" and cert["level"] == "L5"
    assert (g9.evidence / "G1.json").read_text() == "orig"


def test_a_g9_repair_that_fails_the_spec_rules_is_not_packaged(g9, monkeypatch):
    from factory.gates import ablation

    monkeypatch.setattr(
        ablation, "spec_repair", lambda *a: {"ok": False, "instruction": "x", "problems": ["p"]}
    )
    g9.needed.append(1)
    task, cert = g9.call()
    assert g9.calls["packaged"] == [] and (task / "instruction.md").read_text() == "orig"


@pytest.mark.parametrize(
    ("level", "g9_repair", "steps"),
    [("L5", True, 1), ("L4", True, 0), ("L5", False, 0)],
    ids=["l5", "l4", "switched-off"],
)
def test_the_g9_step_runs_on_l5_tasks_only_and_can_be_switched_off(upper, level, g9_repair, steps):
    upper.level["value"] = level
    assert upper.call(g9_repair=g9_repair) is True
    assert len(upper.g9_steps) == steps


def test_candidates_from_takes_a_runs_gate_passers_and_the_switch(tmp_path, monkeypatch):
    from factory import cli

    seen = {}
    result = {"funnel": {"passed": {}, "rejected": {}}, "enough": False, "shipped": []}
    monkeypatch.setattr(cli, "_require_evidence_identity", lambda: None)
    monkeypatch.setattr(cli.generate, "generate", lambda *a, **k: seen.update(k) or result)
    selection = tmp_path / "selection.json"
    selection.write_text(
        json.dumps({"selected": ["a"], "candidates": [{"name": "a"}, {"name": "b"}]})
    )
    monkeypatch.chdir(Path(__file__).resolve().parent.parent)
    cli.main(["generate", "--candidates-from", str(selection), "--no-g9-repair"])
    assert seen["only"] == {"a", "b"} and seen["g9_repair"] is False

"""Repair rounds, the round limit, the ledger's funnel and rejection log."""

import json
from pathlib import Path

import pytest

from factory import environment
from factory.agents.runner import ScriptedRunner
from factory.evidence.ledger import Ledger
from factory.stages import repair, solve, spec

REPO = Path(__file__).resolve().parent.parent
CONFIG = environment.load_config(REPO)
ADAPTER = environment.load_adapter(CONFIG)
GOLDEN = REPO / "tests" / "fixtures" / "golden_task"
INSTRUCTION = (GOLDEN / "instruction.md").read_text()
TEST_PATH = "tests/test_factory_output_lines.py"
GOLDEN_TESTS = (GOLDEN / "feature" / TEST_PATH).read_text()
KNOWN = {s["name"] for s in json.loads((REPO / "reports" / "mine.json").read_text())["symbols"]}


# -- ledger --------------------------------------------------------------------------------
def test_funnel_counts_passes_and_rejections_per_stage(tmp_path):
    ledger = Ledger(tmp_path)
    for cid in ("c1", "c2", "c3"):
        ledger.passed(cid, "proposed")
    ledger.passed("c1", "novel")
    ledger.rejected("c2", "novel", ["upstream hit: max_attempts in src/click/termui.py"])
    ledger.passed("c1", "packaged", repair_round=1)
    ledger.passed("c1", "gates", repair_round=1)
    funnel = ledger.funnel()
    assert funnel["passed"]["proposed"] == 3 and funnel["passed"]["novel"] == 1
    assert funnel["rejected"]["novel"] == 1 and funnel["repair_rounds"] == 1


def test_funnel_counts_candidates_not_events_and_names_the_runner(tmp_path):
    ledger = Ledger(tmp_path, runner="scripted")
    for round_no in (0, 1, 2):
        ledger.passed("c1", "packaged", repair_round=round_no)
    funnel = ledger.funnel()
    assert funnel["passed"]["packaged"] == 1 and funnel["repair_rounds"] == 2
    assert funnel["runner"] == "scripted" and ledger.events[0]["runner"] == "scripted"


def test_rejection_needs_a_reason_and_a_known_stage(tmp_path):
    ledger = Ledger(tmp_path)
    with pytest.raises(ValueError, match="reason"):
        ledger.rejected("c1", "spec", [])
    with pytest.raises(ValueError, match="unknown stage"):
        ledger.passed("c1", "made-up")


def test_rejection_log_keeps_every_run(tmp_path):
    first = Ledger(tmp_path)
    first.rejected("c1", "gates", ["G2 every_feature_test_fails_on_its_own"], gate_report={"x": 1})
    first.write()
    second = Ledger(tmp_path)
    second.rejected("c9", "spec", ["no NEW requirement"])
    second.write()
    log = json.loads((tmp_path / "rejections.json").read_text())
    assert [e["card_id"] for e in log] == ["c1", "c9"] and log[0]["gate_report"] == {"x": 1}
    assert json.loads((tmp_path / "funnel.json").read_text())["rejected"]["spec"] == 1


# -- repair ----------------------------------------------------------------------------------
G3_FAIL = [
    {
        "gate": "G3",
        "checks": {
            "everything_passes": {"pass": False, "detail": "1 feature failed"},
            "three_runs": {"pass": True, "detail": 3},
        },
    }
]
G2_FAIL = [
    {"gate": "G2", "checks": {"failure_is_the_missing_feature": {"pass": False, "detail": "x"}}}
]
G1_PATCH = [
    {"gate": "G1", "checks": {"patch_applies_to_clean_checkout": {"pass": False, "detail": "x"}}}
]


def test_report_text_lists_only_failed_checks():
    assert repair.report_text(G3_FAIL) == "- G3 everything_passes: 1 feature failed"


@pytest.mark.parametrize(
    ("report", "expected"),
    [(G3_FAIL, (True, True)), (G2_FAIL, (False, True)), (G1_PATCH, (True, False))],
    ids=["oracle-ambiguous", "nop-tests-only", "patch-apply-source-only"],
)
def test_the_failed_gate_decides_which_repair_runs(report, expected):
    assert repair.needs(report) == expected


def test_round_beyond_the_limit_is_refused_without_a_model_call():
    out = repair.repair(
        ScriptedRunner({}),
        CONFIG,
        ADAPTER,
        {},
        G3_FAIL,
        round_no=repair.MAX_ROUNDS + 1,
        card={},
        base_files={},
        known=KNOWN,
        image="unused",
        stable=[],
    )
    assert not out["ok"] and "repair limit reached (2 rounds)" in out["problems"][0]


ANCHOR = """        return self.stderr_bytes.decode(self.runner.charset, "replace").replace(
            "\\r\\n", "\\n"
        )
"""
FEATURE = '''
    @property
    def output_lines(self) -> list[str]:
        """The terminal output split into lines, without line endings."""
        return self.output.splitlines()
'''
STRICT = '("alpha\\nbeta\\n", ["alpha", "beta"]),'
OVER_STRICT = '("alpha\\nbeta\\n", ["alpha", "beta", ""]),'
CARD = {"id": "golden", "touched_symbols": ["click.testing.Result"]}


@pytest.fixture(scope="module")
def world():
    tag, _ = environment.ensure_images(REPO)
    raw = environment.export_files(
        tag, CONFIG["environment"]["workdir"], [ADAPTER.SOURCE_DIR, ADAPTER.TESTS_DIR]
    )
    base = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    src = {"src/click/testing.py": base["src/click/testing.py"].replace(ANCHOR, ANCHOR + FEATURE)}
    state = {
        "instruction": INSTRUCTION,
        "requirements": spec.parse_requirements(INSTRUCTION),
        "src": src,
        "tests": {TEST_PATH: GOLDEN_TESTS.replace(STRICT, OVER_STRICT)},
        "patch": "diff --git a/src/click/testing.py b/src/click/testing.py\n",
    }
    assert OVER_STRICT in state["tests"][TEST_PATH]
    return tag, base, state


def run_repair(world, replies, report=G3_FAIL):
    tag, base, state = world
    return repair.repair(
        ScriptedRunner(replies),
        CONFIG,
        ADAPTER,
        state,
        report,
        round_no=1,
        card=CARD,
        base_files=base,
        known=KNOWN,
        image=tag,
        stable=solve.stable_ids(REPO),
    )


def edit(path, search, replace):
    return f"FILE: {path}\n<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"


FIX = edit(TEST_PATH, "        " + OVER_STRICT, "        " + STRICT)


def test_test_repair_fixes_an_over_strict_test_while_source_repair_declines(world):
    out = run_repair(world, {"repair": ["NO CHANGE"], "testgen_b": [FIX]})
    assert out["ok"], out.get("problems")
    golden = json.loads((GOLDEN / "spec.json").read_text())
    assert out["fail_to_pass"] == sorted(golden["fail_to_pass"])
    assert out["state"]["tests"][TEST_PATH] == GOLDEN_TESTS
    assert out["patch"] == world[2]["patch"]  # the implementation was left alone


def test_a_nop_failure_never_calls_source_repair(world):
    out = run_repair(world, {"testgen_b": [FIX]}, report=G2_FAIL)  # no "repair" replies exist
    assert out["ok"], out.get("problems")


def test_test_repair_never_sees_the_reference_implementation(world):
    _, base, state = world
    prompt = repair.test_messages(CONFIG, ADAPTER, state, CARD, base, "- x")[0]["content"]
    assert "class Result:" in prompt and "def output_lines" not in prompt
    source_prompt = repair.source_messages(ADAPTER, state, "- x")[0]["content"]
    assert "def output_lines" in source_prompt and "test_r1_" not in source_prompt


def test_test_repair_may_edit_only_its_own_tests(world):
    out = run_repair(
        world,
        {"repair": ["NO CHANGE"], "testgen_b": [edit("tests/test_basic.py", "import", "import")]},
    )
    assert not out["ok"] and "only your own test files" in out["problems"][0]


def test_source_repair_may_not_edit_tests(world):
    out = run_repair(
        world, {"repair": [edit(TEST_PATH, "import random", "import random")]}, report=G1_PATCH
    )
    assert not out["ok"] and "under tests/ are not allowed" in out["problems"][0]


def test_test_repair_may_not_drop_a_rule(world):
    out = run_repair(
        world,
        {
            "repair": ["NO CHANGE"],
            "testgen_b": [
                edit(TEST_PATH, "    rng = random.Random(20261206)", "    rng = random.Random()")
            ],
        },
    )
    assert not out["ok"] and any("property-style" in p for p in out["problems"])


def test_no_change_from_both_sides_is_not_a_repair(world):
    out = run_repair(world, {"repair": ["NO CHANGE"], "testgen_b": ["NO CHANGE"]})
    assert not out["ok"] and out["problems"] == ["repair proposed no change"]


@pytest.mark.parametrize(
    "reply",
    ["NO CHANGE", "NO CHANGE\n\nThe edits already do what the instruction asks.",
     "NO CHANGE: the implementation is right; the failures are in the tests.", "No change."],
)  # fmt: skip
def test_no_change_with_an_explanation_is_no_change(reply):
    """First live five-task run: three tasks were lost because Sonnet explains its NO CHANGE."""
    from factory.stages import repair

    assert repair._edits(reply) is None


def test_edit_blocks_still_win_over_a_no_change_first_line():
    from factory.stages import repair

    reply = "NO CHANGE\nFILE: src/m.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n"
    assert repair._edits(reply)[0]["path"] == "src/m.py"

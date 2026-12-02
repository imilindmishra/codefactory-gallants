"""Repair rounds, the round limit, the ledger's funnel and rejection log."""

import json
from pathlib import Path

import pytest

from factory import environment
from factory.agents import runner as ar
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
REPORT = [
    {
        "gate": "G3",
        "checks": {
            "everything_passes": {"pass": False, "detail": "1 feature failed"},
            "three_runs": {"pass": True, "detail": 3},
        },
    },
]


def test_report_text_lists_only_failed_checks():
    assert repair.report_text(REPORT) == "- G3 everything_passes: 1 feature failed"


def test_round_beyond_the_limit_is_refused_without_a_model_call(tmp_path):
    fake = ar.FakeAgentRunner(tmp_path, CONFIG, tmp_path / "empty")
    out = repair.repair(
        fake,
        CONFIG,
        ADAPTER,
        {},
        REPORT,
        round_no=repair.MAX_ROUNDS + 1,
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
    }
    assert OVER_STRICT in state["tests"][TEST_PATH]
    return tag, base, state


def run_repair(tmp_path, world, reply):
    tag, base, state = world
    fixtures = tmp_path / "fixtures"
    msgs = repair.messages(CONFIG, ADAPTER, state, repair.report_text(REPORT))
    ar.record_fixture(fixtures, CONFIG, "repair", msgs, reply)
    return repair.repair(
        ar.FakeAgentRunner(tmp_path, CONFIG, fixtures),
        CONFIG,
        ADAPTER,
        state,
        REPORT,
        round_no=1,
        base_files=base,
        known=KNOWN,
        image=tag,
        stable=solve.stable_ids(REPO),
    )


def edit(path, search, replace):
    return f"FILE: {path}\n<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"


def test_repair_fixes_an_over_strict_test_and_rechecks_everything(tmp_path, world):
    out = run_repair(
        tmp_path, world, edit(TEST_PATH, "        " + OVER_STRICT, "        " + STRICT)
    )
    assert out["ok"], out.get("problems")
    golden = json.loads((GOLDEN / "spec.json").read_text())
    assert out["fail_to_pass"] == sorted(golden["fail_to_pass"])
    assert out["state"]["tests"][TEST_PATH] == GOLDEN_TESTS
    assert "+    def output_lines(self) -> list[str]:" in out["patch"]


def test_repair_may_not_edit_existing_repo_tests(tmp_path, world):
    out = run_repair(tmp_path, world, edit("tests/test_basic.py", "import", "import"))
    assert not out["ok"] and "under tests/ are not allowed" in out["problems"][0]


def test_repair_may_not_drop_a_rule(tmp_path, world):
    out = run_repair(
        tmp_path,
        world,
        edit(TEST_PATH, "    rng = random.Random(20261206)", "    rng = random.Random()"),
    )
    assert not out["ok"] and any("property-style" in p for p in out["problems"])

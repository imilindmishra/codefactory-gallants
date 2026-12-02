"""Test writer B: rule checks, list split, and collection in the real task image."""

import json
from pathlib import Path

import pytest

from factory import environment
from factory.agents import runner as ar
from factory.stages import spec, testgen

REPO = Path(__file__).resolve().parent.parent
CONFIG = environment.load_config(REPO)
ADAPTER = environment.load_adapter(CONFIG)
GOLDEN = REPO / "tests" / "fixtures" / "golden_task"
INSTRUCTION = (GOLDEN / "instruction.md").read_text()
REQS = spec.parse_requirements(INSTRUCTION)
SPEC = {"instruction": INSTRUCTION, "requirements": REQS}
GOLDEN_PATH = "tests/test_factory_output_lines.py"
GOLDEN_TESTS = (GOLDEN / "feature" / GOLDEN_PATH).read_text()
KNOWN = {s["name"] for s in json.loads((REPO / "reports" / "mine.json").read_text())["symbols"]}


def problems(files, existing=frozenset({"tests/test_basic.py"})):
    return testgen.check(
        files,
        rules=ADAPTER,
        existing=set(existing),
        tests_dir="tests",
        package="click",
        known=KNOWN,
        requirements=REQS,
        instruction=INSTRUCTION,
    )


def test_golden_feature_tests_follow_every_rule():
    assert problems({GOLDEN_PATH: GOLDEN_TESTS}) == []


def with_line(line, at_top=False):
    text = (line + "\n" + GOLDEN_TESTS) if at_top else (GOLDEN_TESTS + "\n" + line + "\n")
    return {GOLDEN_PATH: text}


@pytest.mark.parametrize(
    ("files", "problem"),
    [
        ({"tests/test_basic.py": GOLDEN_TESTS}, "existing test files are never edited"),
        ({"src/click/test_x.py": GOLDEN_TESTS}, "must be a new tests/test_*.py file"),
        ({"tests/helpers.py": GOLDEN_TESTS}, "must be a new tests/test_*.py file"),
        (with_line("def test_output_lines_extra():\n    pass"), "is not named test_r<n>_"),
        (with_line("def test_r9_extra():\n    pass"), "names R9, which the spec lacks"),
        (
            {GOLDEN_PATH: GOLDEN_TESTS.replace("def test_r3_", "def test_r2_x_")},
            "requirements without a test: ['R3']",
        ),
        (
            with_line("from click.testing import Result, output_lines", at_top=True),
            "module-level import of ['output_lines']",
        ),
        (with_line("import requests", at_top=True), "module-level import of requests"),
        (
            with_line("@pytest.mark.parametrize('x', [1, 2])\ndef test_r1_more(x):\n    pass"),
            "parametrize needs ids=[...] of literal strings",
        ),
        (
            with_line(
                "def test_r1_fs(runner):\n    with runner.isolated_filesystem():\n        pass"
            ),
            "isolated_filesystem is not allowed",
        ),
        (
            {GOLDEN_PATH: GOLDEN_TESTS.replace("random.Random(20261206)", "random.Random()")},
            "(a property-style test)",
        ),
        (
            with_line(
                "def test_r1_example():\n    assert _run('first\\n').output_lines == ['first']"
            ),
            "reuses the instruction's example input 'first'",
        ),
        ({}, "no FILE blocks found"),
    ],
    ids=[
        "edits-existing",
        "outside-tests",
        "not-test-file",
        "untagged",
        "unknown-requirement",
        "requirement-uncovered",
        "module-level-new-symbol",
        "module-level-third-party",
        "parametrize-without-ids",
        "isolated-filesystem",
        "unseeded-random",
        "example-reused",
        "no-files",
    ],
)
def test_each_rule_catches_its_violation(files, problem):
    found = problems(files)
    assert any(problem in p for p in found), found


def test_existing_names_may_be_imported_at_module_level():
    assert problems(with_line("from click.testing import CliRunner", at_top=True)) == []


def test_lists_follow_the_requirement_tags():
    golden = json.loads((GOLDEN / "spec.json").read_text())
    ids = golden["fail_to_pass"] + golden["pass_to_pass_extra"]
    f2p, p2p = testgen.split_lists(ids, REQS)
    assert f2p == sorted(golden["fail_to_pass"]) and p2p == golden["pass_to_pass_extra"]


def test_parse_files_reads_every_block():
    text = (
        f"Here:\nFILE: {GOLDEN_PATH}\n<<<<<<< CONTENT\nx = 1\n>>>>>>> END\n"
        "FILE: tests/test_factory_b.py\n<<<<<<< CONTENT\ny = 2\n>>>>>>> END\n"
    )
    assert testgen.parse_files(text) == {
        GOLDEN_PATH: "x = 1\n",
        "tests/test_factory_b.py": "y = 2\n",
    }


@pytest.fixture(scope="module")
def image_and_files():
    tag, _ = environment.ensure_images(REPO)
    raw = environment.export_files(
        tag, CONFIG["environment"]["workdir"], [ADAPTER.SOURCE_DIR, ADAPTER.TESTS_DIR]
    )
    return tag, {k: v.decode("utf-8", "replace") for k, v in raw.items()}


CARD = {"id": "golden", "touched_symbols": ["click.testing.Result"]}


def run_writer(tmp_path, image_and_files, replies):
    tag, files = image_and_files
    fixtures = tmp_path / "fixtures"
    msgs = testgen.messages(CONFIG, ADAPTER, INSTRUCTION, CARD, files)
    existing = {p for p in files if p.startswith("tests/")}
    for reply in replies:
        ar.record_fixture(fixtures, CONFIG, "testgen_b", msgs, reply)
        found = testgen.check(
            testgen.parse_files(reply),
            rules=ADAPTER,
            existing=existing,
            tests_dir="tests",
            package="click",
            known=KNOWN,
            requirements=REQS,
            instruction=INSTRUCTION,
        )
        if found:
            msgs = [
                *msgs,
                {"role": "assistant", "content": reply},
                {
                    "role": "user",
                    "content": "Rejected:\n- "
                    + "\n- ".join(found)
                    + "\nReply again with every file in full.",
                },
            ]
    return testgen.write_tests(
        ar.FakeAgentRunner(tmp_path, CONFIG, fixtures),
        CONFIG,
        ADAPTER,
        SPEC,
        CARD,
        files,
        KNOWN,
        tag,
    )


def block(text):
    return f"FILE: {GOLDEN_PATH}\n<<<<<<< CONTENT\n{text}>>>>>>> END\n"


def test_golden_tests_through_the_writer_give_the_golden_lists(tmp_path, image_and_files):
    out = run_writer(tmp_path, image_and_files, [block(GOLDEN_TESTS)])
    golden = json.loads((GOLDEN / "spec.json").read_text())
    assert out["ok"], out["attempts"]
    assert out["fail_to_pass"] == sorted(golden["fail_to_pass"])
    assert out["pass_to_pass"] == golden["pass_to_pass_extra"]


def test_prompt_shows_the_spec_and_base_source_but_no_patch(image_and_files):
    _, files = image_and_files
    prompt = testgen.messages(CONFIG, ADAPTER, INSTRUCTION, CARD, files)[0]["content"]
    assert "R1 (NEW)" in prompt and "class Result:" in prompt
    assert "def output_lines" not in prompt  # the base source, not the reference patch


def test_rejected_attempt_is_retried_with_its_problems(tmp_path, image_and_files):
    unseeded = block(GOLDEN_TESTS.replace("random.Random(20261206)", "random.Random()"))
    out = run_writer(tmp_path, image_and_files, [unseeded, block(GOLDEN_TESTS)])
    assert out["ok"] and len(out["attempts"]) == 2
    assert any("property-style" in p for p in out["attempts"][0]["problems"])


# -- 3.12: the reviewer's evasions -----------------------------------------------------------
def with_body(extra):
    return {GOLDEN_PATH: GOLDEN_TESTS + "\n" + extra + "\n"}


@pytest.mark.parametrize(
    ("files", "problem"),
    [
        (
            {GOLDEN_PATH: "if True:\n    from click.testing import output_lines\n" + GOLDEN_TESTS},
            "module-level import of ['output_lines']",
        ),
        (
            {
                GOLDEN_PATH: "try:\n    import requests\nexcept ImportError:\n    pass\n"
                + GOLDEN_TESTS
            },
            "module-level import of requests",
        ),
        (
            with_body("@pytest.mark.parametrize('x', [1], ids=repr)\ndef test_r1_a(x):\n    pass"),
            "parametrize needs ids=[...] of literal strings",
        ),
        (
            with_body(
                "IDS = ['a']\n@pytest.mark.parametrize('x', [1], ids=IDS)\n"
                "def test_r1_b(x):\n    pass"
            ),
            "parametrize needs ids=[...] of literal strings",
        ),
        (
            {
                GOLDEN_PATH: GOLDEN_TESTS.replace(
                    "rng = random.Random(20261206)",
                    "random.Random(20261206)\n    rng = random.Random()",
                )
            },
            "(a property-style test)",
        ),
        (
            with_body("def test_r1_spelled():\n    assert _run('fir' + 'st').output_lines"),
            "reuses the instruction's example input 'first'",
        ),
        (
            with_body(
                "def test_r1_help():\n    import click\n    from click.testing import "
                "CliRunner\n    CliRunner().invoke(click.command()(lambda: None), ['--help'])"
            ),
            "renders wrapped output without setting the width",
        ),
    ],
    ids=[
        "import-inside-if",
        "import-inside-try",
        "ids-repr",
        "ids-variable",
        "unused-seeded-random",
        "concatenated-example",
        "help-without-width",
    ],
)
def test_evasions_from_the_review_are_caught(files, problem):
    found = problems(files)
    assert any(problem in p for p in found), found


def test_help_with_an_explicit_width_is_fine():
    extra = (
        "def test_r1_help():\n    import click\n    from click.testing import CliRunner\n"
        "    CliRunner().invoke(click.command()(lambda: None), ['--help'], "
        "terminal_width=60)"
    )
    assert problems(with_body(extra)) == []


def test_checks_without_adapter_rules_still_apply_the_generic_ones():
    found = testgen.check(
        {
            GOLDEN_PATH: GOLDEN_TESTS + "\ndef test_r1_x(runner):\n"
            "    runner.isolated_filesystem()\n"
        },
        existing=set(),
        tests_dir="tests",
        package="click",
        known=KNOWN,
        requirements=REQS,
        instruction=INSTRUCTION,
    )
    assert found == []  # the banned call is the adapter's rule, not a generic one


def test_volatile_tool_output_gives_the_same_prompt_on_every_run():
    from factory.agents.runner import stable_text

    run1 = "ERROR collecting\n1 error in 0.07s\nat 0x7f3a2b9c1d00 /tmp/pytest-of-u/pytest-4/x"
    run2 = "ERROR collecting\n1 error in 1.93s\nat 0x7f00deadbeef /tmp/pytest-of-u/pytest-9/x"
    assert stable_text(run1) == stable_text(run2)
    attempt = {
        "error": "",
        "regressions_failed": {
            "tests/test_a.py::t": {"outcome": "failed", "message": "<A object at 0x7f3a2b9c1d00>"}
        },
    }
    from factory.stages import solve as solve_stage

    assert "0x<addr>" in solve_stage.feedback(attempt)


def test_thin_requirements_counts_collected_tests_per_new_requirement():
    """4.13: G6 needs a wrong patch that passes some of its requirement's tests."""
    reqs = [
        {"id": "R1", "tag": "NEW"},
        {"id": "R2", "tag": "NEW"},
        {"id": "R3", "tag": "PRESERVED"},
    ]
    ids = [
        "t.py::test_r1_a",
        "t.py::TestK::test_r1_b[1]",
        "t.py::test_r2_only[x]",  # two cases of one function: still one function (4.17)
        "t.py::test_r2_only[y]",
        "t.py::TestA::test_r2_only",  # a subclass re-running one test: one function
        "t.py::TestB::test_r2_only",
        "t.py::test_r3_keep",
    ]
    problems = testgen.thin_requirements(ids, reqs)
    assert len(problems) == 1 and problems[0].startswith("R2 (NEW) has 1 test function(s)")


def test_a_new_requirement_with_one_test_is_sent_back(tmp_path, image_and_files):
    start = GOLDEN_TESTS.index("@pytest.mark.parametrize(")
    end = GOLDEN_TESTS.index("def test_r1_output_lines_includes_stderr_like_output")
    thin = GOLDEN_TESTS[:start] + GOLDEN_TESTS[end:]  # R1 keeps one test
    problem = (
        "R1 (NEW) has 1 test function(s); it needs at least 2 (parametrised cases of one"
        " function count once)"
    )
    tag, files = image_and_files
    fixtures = tmp_path / "fixtures"
    first = testgen.messages(CONFIG, ADAPTER, INSTRUCTION, CARD, files)
    ar.record_fixture(fixtures, CONFIG, "testgen_b", first, block(thin))
    retry = [
        *first,
        {"role": "assistant", "content": block(thin)},
        {
            "role": "user",
            "content": f"Rejected:\n- {problem}\nReply again with every file in full.",
        },
    ]
    ar.record_fixture(fixtures, CONFIG, "testgen_b", retry, block(GOLDEN_TESTS))
    out = testgen.write_tests(
        ar.FakeAgentRunner(tmp_path, CONFIG, fixtures), CONFIG, ADAPTER, SPEC, CARD, files,
        KNOWN, tag,
    )  # fmt: skip
    assert out["ok"] and len(out["attempts"]) == 2
    assert out["attempts"][0]["problems"] == [problem]


def test_test_writer_rejects_plugin_and_hook_code():
    """4.22: feature modules may not register plugins or define pytest hooks."""
    files = with_body(
        "pytest_plugins = [__name__]\n\n\ndef pytest_runtest_makereport(item):\n    pass"
    )
    problems = testgen.check(
        files,
        rules=ADAPTER,
        existing=set(),
        tests_dir="tests",
        package="click",
        known=KNOWN,
        requirements=REQS,
        instruction=INSTRUCTION,
    )
    assert any("uses pytest_plugins" in p for p in problems)
    assert any("defines pytest hook pytest_runtest_makereport" in p for p in problems)

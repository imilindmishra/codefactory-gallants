"""Solver A: edit parsing and application, and the real container check in the task image."""

from pathlib import Path

import pytest

from factory import environment
from factory.agents import runner as ar
from factory.stages import solve

REPO = Path(__file__).resolve().parent.parent
CONFIG = environment.load_config(REPO)
ADAPTER = environment.load_adapter(CONFIG)
FILES = {"src/pkg/a.py": "x = 1\ny = 2\nx = 1\n", "src/pkg/b.py": "def f():\n    return 1\n"}


def block(path, search, replace):
    return f"FILE: {path}\n<<<<<<< SEARCH\n{search}=======\n{replace}>>>>>>> REPLACE\n"


def test_parse_edits_reads_every_block_even_inside_a_fence():
    text = (
        "Plan:\n```\n"
        + block("src/pkg/b.py", "    return 1\n", "    return 2\n")
        + block("src/pkg/new.py", "", "z = 3\n")
        + "```\n"
    )
    edits = solve.parse_edits(text)
    assert [(e["path"], e["search"], e["replace"]) for e in edits] == [
        ("src/pkg/b.py", "    return 1\n", "    return 2\n"),
        ("src/pkg/new.py", "", "z = 3\n"),
    ]
    with pytest.raises(solve.EditError, match="no edit blocks"):
        solve.parse_edits("I would change b.py")


def test_apply_edits_changes_files_and_creates_new_ones():
    edits = solve.parse_edits(
        block("src/pkg/b.py", "    return 1\n", "    return 2\n")
        + block("src/pkg/b.py", "def f():\n", "def f(): # doc\n")
        + block("src/pkg/new.py", "", "z = 3\n")
    )
    changed = solve.apply_edits(FILES, edits, "tests", (".venv",))
    assert changed == {
        "src/pkg/b.py": "def f(): # doc\n    return 2\n",
        "src/pkg/new.py": "z = 3\n",
    }


@pytest.mark.parametrize(
    ("edit", "error"),
    [
        (block("src/pkg/a.py", "x = 1\n", "x = 9\n"), "matches 2 times"),
        (block("src/pkg/b.py", "return 7\n", "x\n"), "matches 0 times"),
        (block("src/pkg/none.py", "a\n", "b\n"), "no such file"),
        (block("src/pkg/a.py", "", "x\n"), "SEARCH is empty but the file exists"),
        (block("tests/test_a.py", "", "def test(): pass\n"), "under tests/"),
        (block(".venv/lib/x.pth", "", "import os\n"), "under .venv/"),
        (block("../outside.py", "", "x\n"), "inside the repository"),
        (block("/etc/passwd", "", "x\n"), "inside the repository"),
    ],
    ids=[
        "ambiguous",
        "not-found",
        "missing-file",
        "create-over-existing",
        "tests-dir",
        "venv",
        "parent-dir",
        "absolute",
    ],
)
def test_apply_edits_refuses(edit, error):
    with pytest.raises(solve.EditError, match=error):
        solve.apply_edits(FILES, solve.parse_edits(edit), "tests", (".venv",))


# -- the real task image -------------------------------------------------------------------
GOLDEN = REPO / "tests" / "fixtures" / "golden_task"
CARD = {"id": "golden", "touched_symbols": ["click.testing.Result"]}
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


@pytest.fixture(scope="module")
def image_and_files():
    tag, _ = environment.ensure_images(REPO)
    raw = environment.export_files(tag, CONFIG["environment"]["workdir"], [ADAPTER.SOURCE_DIR])
    return tag, {k: v.decode() for k, v in raw.items()}


def run_solver(tmp_path, image_and_files, replies, config=CONFIG):
    """Record each reply for the conversation solve() will have built by then, then solve.
    Only edit errors are predictable feedback, so multi-reply runs may fail only on those."""
    tag, files = image_and_files
    instruction = (GOLDEN / "instruction.md").read_text()
    fixtures = tmp_path / "fixtures"
    msgs = solve.messages(config, ADAPTER, instruction, CARD, files)
    for reply in replies:
        ar.record_fixture(fixtures, config, "solver_a", msgs, reply)
        try:
            solve.apply_edits(files, solve.parse_edits(reply), "tests", (".venv",))
            note = None
        except solve.EditError as exc:
            note = solve.feedback({"edit_error": str(exc)})
        if note:
            msgs = [
                *msgs,
                {"role": "assistant", "content": reply},
                {"role": "user", "content": note},
            ]
    stable = solve.stable_ids(REPO)
    return solve.solve(
        ar.FakeAgentRunner(tmp_path, config, fixtures),
        config,
        ADAPTER,
        instruction,
        CARD,
        files,
        tag,
        stable,
    )


def test_prompt_holds_the_instruction_and_the_touched_module(image_and_files):
    _, files = image_and_files
    prompt = solve.messages(CONFIG, ADAPTER, "Do the thing.", CARD, files)[0]["content"]
    assert "Do the thing." in prompt and "### src/click/testing.py" in prompt
    assert "class Result:" in prompt and "Paths under `tests/` are refused" in prompt


def test_golden_change_becomes_a_green_reference_patch(tmp_path, image_and_files):
    out = run_solver(
        tmp_path, image_and_files, [block("src/click/testing.py", ANCHOR, ANCHOR + FEATURE)]
    )
    assert out["ok"], out["attempts"]
    assert "+    def output_lines(self) -> list[str]:" in out["patch"]
    assert out["patch"].startswith("diff --git a/src/click/testing.py b/src/click/testing.py")
    assert out["attempts"][0]["regressions_failed"] == {}


def test_failed_attempt_goes_back_with_its_error_and_the_retry_succeeds(tmp_path, image_and_files):
    bad = block("src/click/testing.py", "    def no_such_line(self):\n", "x\n")
    good = block("src/click/testing.py", ANCHOR, ANCHOR + FEATURE)
    out = run_solver(tmp_path, image_and_files, [bad, good])
    assert out["ok"] and len(out["attempts"]) == 2
    assert "matches 0 times" in out["attempts"][0]["edit_error"]


def test_breaking_existing_behaviour_is_caught(tmp_path, image_and_files):
    broken = block(
        "src/click/testing.py",
        '        return self.output_bytes.decode(self.runner.charset, "replace").replace(\n',
        '        return self.output_bytes.decode(self.runner.charset, "replace")'
        ".upper().replace(\n",
    )
    one_attempt = {**CONFIG, "solve": {"attempts": 1}}
    out = run_solver(tmp_path, image_and_files, [broken], config=one_attempt)
    assert not out["ok"] and len(out["attempts"]) == 1
    assert len(out["attempts"][0]["regressions_failed"]) > 10


def test_feedback_names_failing_tests_and_asks_for_full_edits():
    failed = {"tests/test_a.py::test_x": {"outcome": "failed", "message": "assert 1 == 2"}}
    text = solve.feedback({"error": "", "regressions_failed": failed})
    assert "tests/test_a.py::test_x: assert 1 == 2" in text and "ORIGINAL files" in text

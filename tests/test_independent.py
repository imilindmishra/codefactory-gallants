"""G8 (7.1a): agent C from the instruction alone; three attempts; classification on failure."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.agents.runner import ScriptedRunner
from factory.gates import independent

ADAPTER = SimpleNamespace(
    PACKAGE="pkg",
    SOURCE_DIR="src/pkg",
    TESTS_DIR="tests",
    TEST_CONFIG="pyproject.toml",
    VENV_BIN=".venv/bin",
)
FILES = {"src/pkg/__init__.py": "", "src/pkg/core.py": "def f():\n    return 1\n"}
MODULE_FILES = {
    "src/pkg/__init__.py": "from .core import Widget as Widget\n",
    "src/pkg/core.py": "def f():\n    return 1\n\n\nclass Widget:\n    pass\n\n\n"
    "def helper():\n    pass\n",
}
GOOD = (
    "FILE: src/pkg/core.py\n<<<<<<< SEARCH\n    return 1\n=======\n    return 2\n>>>>>>> REPLACE\n"
)
WRONG = GOOD.replace("return 2", "return 3")
BROKEN = "FILE: src/pkg/core.py\n<<<<<<< SEARCH\nno such line\n=======\nx\n>>>>>>> REPLACE\n"


@pytest.fixture
def task(tmp_path):
    t = tmp_path / "task"
    (t / "solution").mkdir(parents=True)
    (t / "instruction.md").write_text("Make `pkg.core.f` return 2.\n")
    (t / "solution" / "solution.patch").write_text("REFERENCE-SOLUTION-TEXT")
    (t / "tests").mkdir()
    (t / "tests" / "test_secret.py").write_text("SECRET-TEST-TEXT")
    return t


def stubs():
    def make_patch(changed):
        return {"patch": "PATCH:" + changed["src/pkg/core.py"].strip()}

    def grade(patch):
        ok = patch.endswith("return 2")
        records = {
            "t.py::test_r1_f": {"outcome": "passed" if ok else "failed", "message": "assert 3 == 2"}
        }
        return (1.0 if ok else 0.0), records

    return grade, make_patch


def run(task, replies):
    grade, make_patch = stubs()
    return independent.run(
        ScriptedRunner(replies), ADAPTER, task, FILES, "img", "/app", grade, make_patch
    )


def test_a_first_attempt_score_of_one_passes(task):
    result = run(task, {"solver_c": [GOOD]})
    assert result["passed"] and len(result["attempts"]) == 1
    assert independent.judge(result)["pass"]


def test_a_third_attempt_still_passes_and_feedback_names_the_failures(task):
    seen = []

    class Recording(ScriptedRunner):
        def run(self, role, messages):
            seen.append(messages)
            return super().run(role, messages)

    grade, make_patch = stubs()
    result = independent.run(
        Recording({"solver_c": [WRONG, BROKEN, GOOD]}), ADAPTER, task, FILES, "img", "/app",
        grade, make_patch,
    )  # fmt: skip
    assert result["passed"] and [a.get("reward") for a in result["attempts"]] == [0.0, None, 1.0]
    assert "t.py::test_r1_f: assert 3 == 2" in seen[1][-1]["content"]
    assert "could not be applied" in seen[2][-1]["content"]


def test_three_failures_fail_g8_with_a_classification(task):
    classification = '{"class": "over_strict_test", "reason": "checks an exact message"}'
    result = run(task, {"solver_c": [WRONG] * 3, "repair": [classification]})
    assert not result["passed"] and len(result["attempts"]) == 3
    assert result["classification"] == {
        "class": "over_strict_test",
        "reason": "checks an exact message",
    }
    gate = independent.judge(result)
    assert not gate["pass"]
    assert gate["checks"]["independent_solver_scores_one"]["detail"]["rewards"] == [0.0, 0.0, 0.0]


def test_an_unparsable_classification_is_unclassified_not_guessed(task):
    result = run(task, {"solver_c": [WRONG] * 3, "repair": ["I think it is the spec."]})
    assert result["classification"]["class"] == "unclassified"


def test_agent_c_sees_the_instruction_and_named_source_only(task):
    """Independence: never the reference solution, the tests or the card."""
    msgs = independent.messages(ADAPTER, (task / "instruction.md").read_text(), FILES)
    text = msgs[0]["content"]
    assert "Make `pkg.core.f` return 2." in text and "def f():" in text
    assert "REFERENCE-SOLUTION-TEXT" not in text and "SECRET-TEST-TEXT" not in text


@pytest.mark.parametrize(
    ("instruction", "modules"),
    [
        ("Change `pkg.core.f`.", ["src/pkg/core.py"]),
        ("Edit core.py please.", ["src/pkg/core.py"]),
        ("Something vague.", ["src/pkg/__init__.py"]),
        # A re-exported class: the module that defines it (first live run).
        ("Add a flag to `pkg.Widget`.", ["src/pkg/core.py"]),
        ("`pkg.Widget.__init__` takes `x`; `pkg.helper()` too.", ["src/pkg/core.py"]),
    ],
)
def test_modules_named_by_the_instruction(instruction, modules):
    assert independent.modules_for(instruction, ADAPTER, MODULE_FILES) == modules


def test_the_g8_role_and_classifier_prompts_exist():
    for name in ("g8_solve.md", "g8_classify.md"):
        assert (Path(independent.PROMPTS) / name).is_file()


INSTRUCTION = """# Task

Make lines available.

## Requirements

- **R1 (NEW).** `pkg.core.f` returns a list of lines.
- **R2 (PRESERVED).** Output is unchanged.
"""


@pytest.mark.parametrize(
    ("reply", "ok"),
    [
        (INSTRUCTION.replace("a list of lines", "a list of lines, without line endings"), True),
        (INSTRUCTION.replace("- **R2 (PRESERVED).** Output is unchanged.\n", ""), False),
        (INSTRUCTION.replace("R2 (PRESERVED)", "R2 (NEW)"), False),
    ],
    ids=["clarified", "dropped-a-requirement", "retagged-a-requirement"],
)
def test_a_spec_repair_must_keep_every_requirement_id_and_tag(reply, ok):
    """7.1b: an ambiguous spec is reworded, never re-scoped."""
    result = {
        "attempts": [{"failing": []}],
        "classification": {"class": "ambiguous_spec", "reason": "r"},
    }
    out = independent.spec_repair(ScriptedRunner({"repair": [reply]}), INSTRUCTION, result)
    assert out["ok"] is ok, out["problems"]

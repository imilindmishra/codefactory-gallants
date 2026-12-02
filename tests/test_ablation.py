"""G9 spec ablation (7.4): requirement R_k cut from the instruction; agent C's one patch must fail
R_k's tests and pass the rest."""

import json
from types import SimpleNamespace

import pytest

from factory.agents.runner import ScriptedRunner
from factory.gates import ablation

ADAPTER = SimpleNamespace(
    PACKAGE="pkg", SOURCE_DIR="src/pkg", TESTS_DIR="tests", TEST_CONFIG="pyproject.toml",
    VENV_BIN=".venv/bin",
)  # fmt: skip
FILES = {"src/pkg/__init__.py": "", "src/pkg/core.py": "def f():\n    return 0\n"}
INSTRUCTION = """# Task

Change `pkg.core.f`.

## Requirements

- **R1 (NEW).** `f` returns a number above zero,
  and odd.
- **R2 (NEW).** `f` returns a number below ten.
- **R3 (PRESERVED).** Nothing else changes.
"""
F2P = ["t.py::test_r1_positive", "t.py::test_r1_odd", "t.py::test_r2_small"]
P2P = ["t.py::test_old"]


@pytest.fixture
def task(tmp_path):
    t = tmp_path / "task"
    (t / "tests").mkdir(parents=True)
    (t / "instruction.md").write_text(INSTRUCTION)
    (t / "tests" / "fail_to_pass.json").write_text(json.dumps(F2P))
    return t


def edit(value):
    return f"FILE: src/pkg/core.py\n<<<<<<< SEARCH\n    return 0\n=======\n    return {value}\n>>>>>>> REPLACE\n"  # noqa: E501


def grade(patch):
    """Stub test.sh: the patch is 'PATCH:<returned value>'."""
    v = int(patch.rsplit("return ", 1)[1])
    ok = {
        "t.py::test_r1_positive": v > 0,
        "t.py::test_r1_odd": v % 2 == 1,
        "t.py::test_r2_small": v < 10,
        "t.py::test_old": True,
    }
    records = {n: {"outcome": "passed" if p else "failed", "message": "x"} for n, p in ok.items()}
    return (1.0 if all(ok.values()) else 0.0), records


def make_patch(changed):
    return {"patch": "PATCH:" + changed["src/pkg/core.py"].strip()}


def run(task, replies, seen=None):
    class Recording(ScriptedRunner):
        def run(self, role, messages):
            if seen is not None:
                seen.append(messages[0]["content"])
            return super().run(role, messages)

    return ablation.run(Recording({"solver_c": replies}), ADAPTER, task, FILES, grade, make_patch)


def failing(result):
    gate = ablation.judge(result)
    return sorted(n for n, c in gate["checks"].items() if not c["pass"])


def test_each_tested_requirement_ablated_once_and_the_gate_passes(task):
    seen = []
    # Without R1: C returns 2 (small, but even) -> an R1 test fails, R2 passes.
    # Without R2: C returns 11 (positive, odd, not small) -> only R2's test fails.
    result = run(task, [edit(2), edit(11)], seen)
    assert list(result["requirements"]) == ["R1", "R2"]  # R3 has no feature tests
    assert result["requirements"]["R1"]["own_tests_failed"] == ["t.py::test_r1_odd"]
    assert failing(result) == []
    # C never sees the requirement it is ablating, nor its continuation line, but sees the rest.
    assert "above zero" not in seen[0] and "and odd" not in seen[0] and "below ten" in seen[0]
    assert "below ten" not in seen[1] and "above zero" in seen[1]


@pytest.mark.parametrize(
    ("replies", "fails"),
    [
        # C met R1 without being told it: R1 carries nothing the tests need.
        ([edit(3), edit(11)], ["each_requirement_is_needed"]),
        # Without R2, C broke an R1 test too.
        ([edit(2), edit(12)], ["nothing_else_breaks"]),
        # An edit that does not apply is not a pass.
        ([edit(2), "FILE: src/pkg/core.py\n<<<<<<< SEARCH\nnope\n=======\nx\n>>>>>>> REPLACE\n"],
         ["every_ablation_graded"]),
    ],
    ids=["requirement-not-needed", "collateral-failure", "unappliable-edit"],
)  # fmt: skip
def test_the_gate_fails(task, replies, fails):
    assert failing(run(task, replies)) == fails


def test_no_tested_requirement_fails(task):
    (task / "tests" / "fail_to_pass.json").write_text(json.dumps(["t.py::test_other"]))
    assert failing(run(task, [])) == ["some_requirement_ablated"]

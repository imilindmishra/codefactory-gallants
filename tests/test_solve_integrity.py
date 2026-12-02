"""Superseded tolerance, edit restrictions and the guard on the reference patch (3.9)."""

from types import SimpleNamespace

import pytest

from factory.agents.runner import ScriptedRunner
from factory.stages import solve

ADAPTER = SimpleNamespace(
    SOURCE_DIR="src/pkg",
    PACKAGE="pkg",
    TESTS_DIR="tests",
    TEST_CONFIG="pyproject.toml",
    VENV_BIN=".venv/bin",
    TEST_CMD=("python", "-m", "pytest"),
)
CONFIG = {
    "repo": {"base_commit": "a" * 40},
    "environment": {"workdir": "/app"},
    "solve": {"attempts": 1},
}
FILES = {
    "src/pkg/types.py": "class Choice:\n    pass\n",
    "tests/test_types.py": (
        "def test_choice_old():\n    assert Choice().x == 1\n\n"
        "class TestMore:\n    def test_choice_case(self):\n        Choice()\n\n"
        "def test_unrelated():\n    assert 1 == 1\n"
    ),
}
CARD = {"touched_symbols": ["pkg.types.Choice.__init__"]}
EDIT = "FILE: src/pkg/types.py\n<<<<<<< SEARCH\n    pass\n=======\n    x = 2\n>>>>>>> REPLACE\n"
CHOICE = "tests/test_types.py::test_choice_old"
IN_CLASS = "tests/test_types.py::TestMore::test_choice_case"
UNRELATED = "tests/test_types.py::test_unrelated"


def assertion(message="assert 2 == 1"):
    return {"outcome": "failed", "kind": "assertion", "type": "AssertionError", "message": message}


def run(monkeypatch, failed, *, max_superseded=10, patch="+    x = 2\n"):
    monkeypatch.setattr(
        solve,
        "check_in_container",
        lambda *a: {
            "ok": not failed,
            "patch": patch,
            "regressions_failed": failed,
            "collection_errors": [],
            "error": "",
        },
    )
    return solve.solve(
        ScriptedRunner({"solver_a": [EDIT]}),
        CONFIG,
        ADAPTER,
        "instr",
        CARD,
        FILES,
        "img",
        [CHOICE, IN_CLASS, UNRELATED],
        max_superseded=max_superseded,
    )


def test_assertion_failure_in_a_test_of_the_touched_symbol_is_superseded(monkeypatch):
    out = run(monkeypatch, {CHOICE: assertion("assert 2 == 1"), IN_CLASS: assertion("x")})
    assert out["ok"] and out["superseded"] == {CHOICE: "assert 2 == 1", IN_CLASS: "x"}


@pytest.mark.parametrize(
    ("failed", "max_superseded"),
    [
        ({UNRELATED: assertion()}, 10),
        (
            {
                CHOICE: {
                    "outcome": "failed",
                    "kind": "exception",
                    "type": "ValueError",
                    "message": "ValueError: boom",
                }
            },
            10,
        ),
        ({CHOICE: {"outcome": "error", "kind": "setup", "message": "fixture"}}, 10),
        ({CHOICE: {"outcome": "missing"}}, 10),
        ({CHOICE: assertion(), UNRELATED: assertion()}, 10),
        ({CHOICE: assertion()}, 0),
        ({CHOICE: assertion(), IN_CLASS: assertion()}, 1),
    ],
    ids=[
        "unrelated-test",
        "exception-not-assertion",
        "setup-error",
        "missing",
        "one-unrelated-among-related",
        "no-changed-requirement",
        "over-the-cap",
    ],
)
def test_failure_that_is_not_a_superseded_assertion_fails_the_attempt(
    monkeypatch, failed, max_superseded
):
    out = run(monkeypatch, failed, max_superseded=max_superseded)
    assert not out["ok"]


def test_reference_patch_must_pass_the_patch_guard(monkeypatch):
    out = run(monkeypatch, {}, patch="+++ b/src/pkg/types.py\n+import atexit\n")
    assert not out["ok"] and "patch guard" in out["attempts"][0]["error"]


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("pyproject.toml", "test configuration is not editable"),
        ("conftest.py", "conftest.py changes how tests run"),
        ("src/pkg/sitecustomize.py", "sitecustomize.py changes how tests run"),
        ("src/pkg/usercustomize.py", "usercustomize.py changes how tests run"),
        ("src/pkg/hook.pth", "hook.pth changes how tests run"),
    ],
    ids=["pytest-config", "root-conftest", "sitecustomize", "usercustomize", "pth"],
)
def test_edits_that_change_how_tests_run_are_refused(path, message):
    edit = solve.parse_edits(f"FILE: {path}\n<<<<<<< SEARCH\n=======\nx = 1\n>>>>>>> REPLACE\n")
    with pytest.raises(solve.EditError, match=message):
        solve.apply_edits({}, edit, "tests", (".venv",), ("pyproject.toml",))

"""G6: planted failures for each check, and the wrong-implementation stage's plumbing."""

import copy
from types import SimpleNamespace

import pytest

from factory.agents.runner import ScriptedRunner
from factory.gates import wrong_impl
from factory.stages import wrong

R1A, R1B, R2A, REG = (
    "tests/t.py::test_r1_a",
    "tests/t.py::test_r1_b",
    "tests/t.py::test_r2_a",
    "tests/test_old.py::test_x",
)


def good():
    return {
        "R1": {
            "present": True,
            "reward": 0.67,
            "tests": {R1A: "failed", R1B: "passed", R2A: "passed", REG: "passed"},
        },
        "R2": {
            "present": True,
            "reward": 0.67,
            "tests": {R1A: "passed", R1B: "passed", R2A: "failed", REG: "passed"},
        },
    }


def failed(results):
    return sorted(n for n, c in wrong_impl.judge(results)["checks"].items() if not c["pass"])


def test_each_wrong_patch_caught_by_its_own_requirement_passes():
    assert failed(good()) == []


def plant(rid, **tests):
    results = copy.deepcopy(good())
    results[rid]["tests"].update(tests)
    return results


@pytest.mark.parametrize(
    ("results", "caught_by"),
    [
        ({**good(), "R2": {"present": False}}, ["every_new_requirement_has_a_wrong_patch"]),
        ({}, ["every_new_requirement_has_a_wrong_patch"]),
        (plant("R1", **{R1A: "passed"}), ["each_wrong_patch_is_caught_by_its_requirement"]),
        (plant("R1", **{R2A: "failed"}), ["each_wrong_patch_breaks_only_its_requirement"]),
        (plant("R2", **{REG: "failed"}), ["each_wrong_patch_breaks_only_its_requirement"]),
    ],
    ids=[
        "one-requirement-without-wrong-patch",
        "no-wrong-patches",
        "wrong-patch-uncaught",
        "breaks-another-requirement",
        "breaks-a-regression",
    ],
)
def test_g6_catches_planted_failure(results, caught_by):
    assert failed(results) == caught_by


def test_patched_files_applies_the_reference_patch_to_base_files():
    base = {"src/pkg/m.py": "a = 1\nb = 2\n"}
    patch = (
        "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"
        "@@ -1,2 +1,2 @@\n a = 1\n-b = 2\n+b = 3\n"
    )
    assert wrong.patched_files(base, patch) == {"src/pkg/m.py": "a = 1\nb = 3\n"}


def test_wrong_stage_keeps_only_patches_that_spare_the_repos_own_tests(tmp_path, monkeypatch):
    task = tmp_path / "task"
    (task / "solution").mkdir(parents=True)
    (task / "instruction.md").write_text(
        "## Requirements\n\n- **R1 (NEW).** a\n- **R2 (NEW).** b\n- **R3 (PRESERVED).** c\n"
    )
    (task / "solution" / "solution.patch").write_text(
        "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"
        "@@ -1 +1 @@\n-x = 1\n+x = 2\n"
    )
    edit = "FILE: src/pkg/m.py\n<<<<<<< SEARCH\nx = 2\n=======\nx = 3\n>>>>>>> REPLACE\n"
    outcomes = iter(
        [
            {"ok": True, "patch": "PATCH-R1"},
            {"ok": False, "patch": "p", "regressions_failed": {REG: {}}, "error": ""},
        ]
    )
    monkeypatch.setattr(wrong.solve, "check_in_container", lambda *a: next(outcomes))
    adapter = SimpleNamespace(
        PACKAGE="pkg", TESTS_DIR="tests", TEST_CONFIG="pyproject.toml", VENV_BIN=".venv/bin"
    )
    config = {"environment": {"workdir": "/app"}}
    out = wrong.make(
        ScriptedRunner({"wrong_impl": [edit, edit]}),
        config,
        adapter,
        task,
        {"src/pkg/m.py": "x = 1\n"},
        "img",
        [REG],
        tmp_path / "wrong",
    )
    assert set(out) == {"R1", "R2"}  # one per NEW requirement, none for PRESERVED
    assert out["R1"]["ok"] and (tmp_path / "wrong" / "R1.patch").read_text() == "PATCH-R1"
    assert not out["R2"]["ok"] and "breaks the repo's own tests" in out["R2"]["problems"][0]
    assert not (tmp_path / "wrong" / "R2.patch").exists()

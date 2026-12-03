"""G6: planted failures for each check, and the wrong-implementation stage's plumbing."""

import copy
from types import SimpleNamespace

import pytest

from factory.agents.runner import ScriptedRunner
from factory.gates import wrong_impl
from factory.stages import wrong

R1A, R1B, R2A, R2B, REG = (
    "tests/t.py::test_r1_a",
    "tests/t.py::test_r1_b",
    "tests/t.py::test_r2_a",
    "tests/t.py::test_r2_b",
    "tests/test_old.py::test_x",
)


def good():
    """Each wrong patch fails one of its requirement's two tests and passes the other."""
    base = {R1A: "passed", R1B: "passed", R2A: "passed", R2B: "passed", REG: "passed"}
    return {
        "R1": {"present": True, "reward": 0.8, "tests": base | {R1A: "failed"}},
        "R2": {"present": True, "reward": 0.8, "tests": base | {R2A: "failed"}},
    }


MISSING = {"outcome": "failed", "kind": "missing_symbol", "type": "AttributeError"}
STUB = {"outcome": "failed", "kind": "exception", "type": "NotImplementedError"}
PARTLY = ["each_wrong_patch_partly_implements_its_requirement"]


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
        # M4 reviews 1 and 2: a wrong patch must pass some of its requirement's tests.
        (plant("R2", **{R2A: MISSING, R2B: dict(MISSING)}), PARTLY),
        (plant("R1", **{R1A: STUB, R1B: dict(STUB)}), PARTLY),
        (plant("R1", **{R1A: "failed", R1B: "failed"}), PARTLY),
        # M4 review 3: a `return []` stub passes one parametrised case ([empty]) of a function.
        (
            {
                **good(),
                "R2": {
                    "present": True,
                    "reward": 0.5,
                    "tests": {R1A: "passed", R1B: "passed", REG: "passed"}
                    | {f"{R2A}[empty]": "passed", f"{R2A}[two-lines]": "failed", R2B: "failed"},
                },
            },
            PARTLY,
        ),
    ],
    ids=[
        "one-requirement-without-wrong-patch",
        "no-wrong-patches",
        "wrong-patch-uncaught",
        "breaks-another-requirement",
        "breaks-a-regression",
        "no-op-or-deleted-feature",
        "not-implemented-stub",
        "return-empty-stub",
        "stub-matching-one-parametrised-case",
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
    broken = {"ok": False, "patch": "p", "regressions_failed": {REG: {}}, "error": ""}
    # R1 is accepted at once; every attempt for R2 breaks the repo's tests.
    outcomes = iter([{"ok": True, "patch": "PATCH-R1"}] + [broken] * wrong.ATTEMPTS)
    monkeypatch.setattr(wrong.solve, "check_in_container", lambda *a: next(outcomes))
    monkeypatch.setattr(wrong, "grade", lambda *a: [])
    adapter = SimpleNamespace(
        PACKAGE="pkg", TESTS_DIR="tests", TEST_CONFIG="pyproject.toml", VENV_BIN=".venv/bin"
    )
    config = {"environment": {"workdir": "/app"}}
    # An earlier round's R2 patch must not survive: G6 would grade it as this round's.
    (tmp_path / "wrong").mkdir()
    (tmp_path / "wrong" / "R2.patch").write_text("OLD")
    out = wrong.make(
        ScriptedRunner({"wrong_impl": [edit] * (1 + wrong.ATTEMPTS)}),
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
    assert len(out["R2"]["attempts"]) == wrong.ATTEMPTS
    assert not (tmp_path / "wrong" / "R2.patch").exists()


def test_a_stub_wrong_patch_is_sent_back_once_with_g6s_reason(tmp_path, monkeypatch):
    """M4 review 3, suspicion 4: the stage enforces the partial-implementation rule itself."""
    task = tmp_path / "task"
    (task / "solution").mkdir(parents=True)
    (task / "instruction.md").write_text("## Requirements\n\n- **R1 (NEW).** a\n")
    (task / "solution" / "solution.patch").write_text(
        "diff --git a/src/pkg/m.py b/src/pkg/m.py\n--- a/src/pkg/m.py\n+++ b/src/pkg/m.py\n"
        "@@ -1 +1 @@\n-x = 1\n+x = 2\n"
    )
    stub = "FILE: src/pkg/m.py\n<<<<<<< SEARCH\nx = 2\n=======\nx = None\n>>>>>>> REPLACE\n"
    partial = "FILE: src/pkg/m.py\n<<<<<<< SEARCH\nx = 2\n=======\nx = 3\n>>>>>>> REPLACE\n"
    monkeypatch.setattr(
        wrong.solve, "check_in_container", lambda img, wd, ad, files, st: {
            "ok": True, "patch": "PATCH " + files["src/pkg/m.py"]}
    )  # fmt: skip
    graded = []

    def grade(task_dir, rid, patch):
        graded.append(patch)
        return ["each_wrong_patch_partly_implements_its_requirement: {}"] if "None" in patch else []

    monkeypatch.setattr(wrong, "grade", grade)
    seen = []

    class Recording(ScriptedRunner):
        def run(self, role, messages):
            seen.append(messages)
            return super().run(role, messages)

    adapter = SimpleNamespace(
        PACKAGE="pkg", TESTS_DIR="tests", TEST_CONFIG="pyproject.toml", VENV_BIN=".venv/bin"
    )
    out = wrong.make(
        Recording({"wrong_impl": [stub, partial]}),
        {"environment": {"workdir": "/app"}},
        adapter,
        task,
        {"src/pkg/m.py": "x = 1\n"},
        "img",
        [REG],
        tmp_path / "wrong",
    )
    assert out["R1"]["ok"] and len(out["R1"]["attempts"]) == 2
    assert (tmp_path / "wrong" / "R1.patch").read_text() == "PATCH x = 3\n"
    assert "partly_implements" in seen[1][-1]["content"] and len(seen[1]) == 3
    assert "partial" in seen[0][0]["content"]  # the prompt states the rule


def test_run_replays_each_wrong_patch_and_keeps_full_records(tmp_path, monkeypatch):
    """Covers run() itself: it once called a helper G4 had removed."""
    import json

    task, evidence = tmp_path / "task", tmp_path / "ev"
    (task / "tests").mkdir(parents=True)
    (task / "tests" / "fail_to_pass.json").write_text(json.dumps([R1A]))
    (task / "tests" / "pass_to_pass.json").write_text(json.dumps([REG]))
    (task / "instruction.md").write_text("## Requirements\n\n- **R1 (NEW).** Does a thing.\n")
    (evidence / "wrong").mkdir(parents=True)
    (evidence / "wrong" / "R1.patch").write_text("diff\n")
    junit = (
        '<testsuites><testsuite><testcase classname="tests.t" name="test_r1_a">'
        '<failure message="AssertionError: x">assert 1 == 2</failure></testcase>'
        '<testcase classname="tests.test_old" name="test_x"/></testsuite></testsuites>'
    )
    monkeypatch.setattr(
        wrong_impl.determinism, "_run_test_sh", lambda *a: {"reward": 0.5, "junit": junit}
    )
    results = wrong_impl.run(task, evidence, "img")
    assert results["R1"]["tests"][R1A]["outcome"] == "failed"
    assert results["R1"]["tests"][REG] == {"outcome": "passed"}
    assert wrong_impl.inputs(task) == ["wrong/R1.patch"]


def test_every_determinism_helper_other_modules_use_exists():
    import re
    from pathlib import Path

    from factory.gates import determinism

    used = {
        name
        for path in (Path(wrong_impl.__file__).parent.parent).rglob("*.py")
        for name in re.findall(r"\bdeterminism\.(\w+)", path.read_text())
    }
    assert used and all(hasattr(determinism, n) for n in used), sorted(used)


def test_editing_a_saved_wrong_patch_makes_g6_stale_and_drops_the_level(tmp_path, clean_identity):
    import json

    from factory.evidence import provenance
    from factory.gates import levels, trace

    task, evidence = tmp_path / "task", tmp_path / "ev"
    task.mkdir()
    (task / "task.toml").write_text("[metadata]\n")
    (task / "instruction.md").write_text("## Requirements\n\n- **R1 (NEW).** A thing.\n")
    (evidence / "wrong").mkdir(parents=True)
    (evidence / "wrong" / "R1.patch").write_text("wrong patch\n")
    sha = provenance.tree_sha256(task)
    for n in range(1, 8):
        prov = {
            "package_sha256": sha,
            "factory_source_sha256": provenance.source_sha256(),
            "factory_commit": "c" * 40,
        }
        if n == 6:
            prov["inputs"] = provenance.input_hashes(evidence, ["wrong/R1.patch"])
        if n == 5:
            prov["inputs"] = provenance.input_hashes(evidence, trace.INPUTS)
        (evidence / f"G{n}.json").write_text(json.dumps({"pass": True, "provenance": prov}))
    assert levels.certify(task, evidence)["level"] == "L4"
    (evidence / "wrong" / "R1.patch").write_text("a different patch\n")
    cert = levels.certify(task, evidence)
    assert cert["level"] == "L3" and cert["gates"]["G6"]["stale"]
    assert provenance.stale_evidence(task, evidence) == ["G6.json"]


def test_grade_replays_through_the_golden_package(tmp_path):
    """M4 review 4, suspicion 2: `grade` itself, in Docker, on the real golden package."""
    from pathlib import Path

    from factory.packager import build_from_spec_dir

    repo = Path(__file__).resolve().parent.parent
    task = build_from_spec_dir(repo, repo / "tests" / "fixtures" / "golden_task", tmp_path)
    reference = (task / "solution" / "solution.patch").read_text()
    stub = reference.replace("        return self.output.splitlines()", "        return []")
    assert stub != reference
    problems = wrong.grade(task, "R2", stub)
    assert any(p.startswith("each_wrong_patch_partly_implements_its_requirement") for p in problems)
    kept = repo / "reports" / "golden" / "golden-output-lines" / "wrong" / "R1.patch"
    assert wrong.grade(task, "R1", kept.read_text()) == []

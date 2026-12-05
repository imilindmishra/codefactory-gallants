"""G7: the mutator, the verdict (planted failures) and the hardening stage."""

import ast
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.agents.runner import ScriptedRunner
from factory.gates import mutation, mutator
from factory.stages import harden, spec

REPO = Path(__file__).resolve().parent.parent
GOLDEN_PATCH = (REPO / "tests" / "fixtures" / "golden_task" / "solution.patch").read_text()
SAMPLE = '''def f(x, items):
    """Doc."""
    if x < 3 and not items:
        raise ValueError("bad")
    y = x + 1
    return y == 2
'''


def test_added_lines_follow_the_hunk_headers():
    assert mutator.added_lines(GOLDEN_PATCH) == {"src/click/testing.py": set(range(312, 323))}


def test_every_family_appears_and_each_mutant_changes_one_span():
    found = mutator.mutants("m.py", SAMPLE, {2, 3, 4, 5, 6})
    assert {m["family"] for m in found} == {
        "comparison_flip",
        "boundary_shift",
        "boolean_negation",
        "constant_swap",
        "return_replacement",
        "statement_deletion",
        "exception_swap",
    }
    for m in found:
        ast.parse(m["source"])
        changed = [
            line
            for line in m["diff"].splitlines()
            if line.startswith(("-", "+")) and not line.startswith(("---", "+++"))
        ]
        assert len(changed) == 2, m["diff"]


def test_only_added_lines_are_mutated_and_docstrings_are_equivalent():
    found = mutator.mutants("m.py", SAMPLE, {2})
    assert found and all(m["line"] == 2 and m["equivalent"] == "docstring" for m in found)
    negation = next(
        m for m in mutator.mutants("m.py", SAMPLE, {3}) if m["mutated"].startswith("not (")
    )
    assert negation["original"] == "x < 3 and not items"  # the condition, not the if statement


def result(killed, survivors=0, equivalent=0, baseline="passed"):
    mutants = (
        [
            {
                "killed": True,
                "equivalent": None,
                "family": "return_replacement",
                "stub": True,
                "killed_by": ["t.py::test_r1_a[x]", "t.py::test_r1_b"],
            }
        ]
        * killed
        + [
            {
                "id": f"s{i}",
                "family": "constant_swap",
                "line": 1,
                "diff": "-a\n+b\n",
                "killed": False,
                "equivalent": None,
            }
            for i in range(survivors)
        ]
        + [{"killed": False, "equivalent": "docstring"}] * equivalent
    )
    return {"baseline": {"t": baseline}, "mutants": mutants}


FUNCTIONS = {"R1": {"t.py::test_r1_a", "t.py::test_r1_b"}}
STUB = "every_new_test_function_fails_a_stub"


def failed(res, functions=FUNCTIONS):
    return sorted(n for n, c in mutation.judge(res, functions)["checks"].items() if not c["pass"])


@pytest.mark.parametrize(
    ("res", "caught_by"),
    [
        (result(9, 1), []),
        (result(9, 1, equivalent=5), []),
        (result(8, 2), ["triaged_kill_rate_meets_threshold"]),
        (
            result(0, 0, equivalent=3),
            [
                "every_new_test_function_fails_a_stub",
                "mutants_generated",
                "triaged_kill_rate_meets_threshold",
            ],
        ),
        (result(10, 0, baseline="failed"), ["baseline_passes"]),
        (
            result(0, 0),
            [
                "every_new_test_function_fails_a_stub",
                "mutants_generated",
                "triaged_kill_rate_meets_threshold",
            ],
        ),
    ],
    ids=[
        "exactly-90-percent",
        "equivalent-survivors-excluded",
        "below-90-percent",
        "only-equivalent-mutants",
        "baseline-fails",
        "no-mutants",
    ],
)
def test_g7_verdict(res, caught_by):
    assert failed(res) == caught_by


def test_a_new_test_function_no_stub_fails_is_caught():
    """M4 review 4, finding 3: a hasattr/isinstance-style function passes any stub."""
    weak = {"R1": FUNCTIONS["R1"] | {"t.py::TestK::test_r1_has_attribute"}}
    assert failed(result(10, 0), weak) == [STUB]
    detail = mutation.judge(result(10, 0), weak)["checks"][STUB]["detail"]
    assert detail == {"R1": ["t.py::TestK::test_r1_has_attribute"]}
    assert failed(result(10, 0), None) == [STUB]  # not given: unproven, so it fails
    constant_only = result(10, 0)
    for m in constant_only["mutants"]:
        m["family"], m["stub"] = "constant_swap", False  # killed, but not by a stub mutant
    assert failed(constant_only) == [STUB]


def test_scores_and_survivor_diffs_are_reported():
    out = mutation.judge(result(8, 2, equivalent=2), FUNCTIONS)
    assert out["scores"] == {"raw": 0.6667, "triaged": 0.8}
    detail = out["checks"]["triaged_kill_rate_meets_threshold"]["detail"]
    assert [s["diff"] for s in detail["survivors"]] == ["-a\n+b\n", "-a\n+b\n"]


# -- hardening -------------------------------------------------------------------------------
INSTRUCTION = "## Requirements\n\n- **R1 (NEW).** x\n"
ADAPTER = SimpleNamespace(
    PACKAGE="pkg",
    TESTS_DIR="tests",
    SOURCE_DIR="src/pkg",
    TEST_CMD=("python",),
    BANNED_TEST_CALLS=(),
    WRAPPING_CALLS=(),
    WIDTH_SETTINGS=(),
)
CONFIG = {"repo": {"base_commit": "a" * 40}, "environment": {"workdir": "/app"}}
OLD = "import random\n\ndef test_r1_a():\n    r = random.Random(1)\n    assert r.random()\n"
STATE = {
    "instruction": INSTRUCTION,
    "requirements": spec.parse_requirements(INSTRUCTION),
    "tests": {"tests/test_factory_x.py": OLD},
}
SURVIVOR = [
    {"family": "constant_swap", "path": "src/pkg/m.py", "line": 3, "original": "1", "mutated": "2"}
]


def run_harden(monkeypatch, reply):
    monkeypatch.setattr(
        harden.testgen,
        "collect",
        lambda image, workdir, adapter, files: (
            sorted(f"{p}::test_r1_{i}" for i, p in enumerate(files)),
            "",
        ),
    )
    return harden.harden(
        ScriptedRunner({"testgen_b": [reply]}),
        CONFIG,
        ADAPTER,
        STATE,
        SURVIVOR,
        card={"touched_symbols": []},
        base_files={},
        known=set(),
        image="img",
    )


def block(path, text):
    return f"FILE: {path}\n<<<<<<< CONTENT\n{text}>>>>>>> END\n"


def test_hardening_adds_new_test_files(monkeypatch):
    new = "def test_r1_kills_it():\n    assert 1 + 1 == 2\n"
    out = run_harden(monkeypatch, block("tests/test_factory_x_hardening.py", new))
    assert out["ok"] and out["added"] == ["tests/test_factory_x_hardening.py"]
    assert len(out["fail_to_pass"]) == 2


def test_hardening_may_not_edit_existing_test_files(monkeypatch):
    out = run_harden(monkeypatch, block("tests/test_factory_x.py", OLD + "\n"))
    assert not out["ok"] and "must add new files" in out["problems"][0]


def test_hardening_tests_follow_every_rule(monkeypatch):
    out = run_harden(
        monkeypatch, block("tests/test_factory_x_hardening.py", "def test_untagged():\n    pass\n")
    )
    assert not out["ok"] and any("not named test_r<n>_" in p for p in out["problems"])


def test_no_survivors_means_no_change():
    out = harden.harden(
        ScriptedRunner({}),
        CONFIG,
        ADAPTER,
        STATE,
        [],
        card={},
        base_files={},
        known=set(),
        image="img",
    )
    assert out["ok"] and out["unchanged"]


def test_hardening_prompt_shows_the_mutated_line(monkeypatch):
    text = harden.messages(CONFIG, ADAPTER, STATE, {"touched_symbols": []}, {}, SURVIVOR)
    assert "constant_swap at src/pkg/m.py:3: `1` became `2`" in text[0]["content"]


STUB_SAMPLE = """class R:
    @property
    def lines(self) -> list[str]:
        return self.output.split("\\n")

    def _ol(self):
        return self.output.splitlines()

    output_lines = property(_ol)

    def name(self):
        return "x"
"""


def test_stub_mutants_keep_the_type_and_never_delete_a_definition():
    """M4 review 5, findings 1 and 2: `return None` is no stub of a list-returning feature (an
    isinstance test catches it while `return []` passes), and deleting `name = property(...)`
    removes the name instead of stubbing it."""
    lines = set(range(1, STUB_SAMPLE.count("\n") + 2))
    flags = {
        (m["line"], m["mutated"]): m["stub"]
        for m in mutator.mutants("m.py", STUB_SAMPLE, lines)
        if m["family"] in ("return_replacement", "statement_deletion")
    }
    assert flags[(4, "return []")] and not flags[(4, "return None")]
    assert flags[(7, "return None")]  # no type known: None is the stub
    assert not flags[(9, "pass")]  # the class-level definition
    assert flags[(12, "return ''")] and not flags[(12, "return None")]


def test_a_mutant_run_without_a_report_credits_no_test():
    res = result(10, 0)
    res["mutants"].append(
        {"killed": True, "equivalent": None, "family": "statement_deletion", "stub": True,
         "killed_by": [], "no_report": True}
    )  # fmt: skip
    weak = {"R1": FUNCTIONS["R1"] | {"t.py::test_r1_only_broken_runs_fail_it"}}
    assert failed(res, weak) == [STUB]


REVIEWER_REFERENCE = """class Result:
    @property
    def output_lines(self) -> list[str]:
        lines = self.output.split("\\n")
        if lines and lines[-1] == "":
            lines.pop()
        return lines

    def quoted(self) -> "list[str]":
        return self.output.splitlines()
"""


def test_deleting_a_binding_read_later_is_a_crash_not_a_stub():
    """7.8 (M4 review 6: 1): deleting `lines = ...` makes the feature raise NameError, which an
    `isinstance(..., list)` test 'catches'; it must not credit that test as failing a stub."""
    lines = set(range(1, REVIEWER_REFERENCE.count("\n") + 2))
    flags = {
        (m["line"], m["family"], m["mutated"]): m["stub"]
        for m in mutator.mutants("m.py", REVIEWER_REFERENCE, lines)
        if m["family"] in ("return_replacement", "statement_deletion")
    }
    assert not flags[(4, "statement_deletion", "pass")]  # lines = ... (read later)
    assert flags[(6, "statement_deletion", "pass")]  # lines.pop() binds nothing
    assert flags[(7, "return_replacement", "return []")]


def test_an_isinstance_only_test_of_the_reviewer_reference_is_weak():
    """The reviewer's case end to end through the stub check: the binding deletion crashes and
    kills everything, the real stubs (`return []`, deleting the pop) pass an isinstance test."""
    found = [
        m
        for m in mutator.mutants("m.py", REVIEWER_REFERENCE, set(range(3, 8)))
        if m["family"] in ("return_replacement", "statement_deletion")
    ]
    for m in found:
        crash = m["line"] == 4 and m["family"] == "statement_deletion"
        m["killed"], m["killed_by"] = crash, ["t.py::test_r1_is_list"] if crash else []
    weak = mutation.weak_functions(found, {"R1": {"t.py::test_r1_is_list"}})
    assert weak == {"R1": ["t.py::test_r1_is_list"]}


def test_a_quoted_return_annotation_gives_no_typed_stub():
    """7.8 suspicion 1: `-> "list[str]"` is a string; reading it as a str gave `return ''`."""
    found = mutator.mutants("m.py", REVIEWER_REFERENCE, {10})
    returns = {m["mutated"]: m["stub"] for m in found if m["family"] == "return_replacement"}
    assert "return ''" not in returns and returns.get("return None") is True


def test_check_names_do_not_hard_code_the_threshold():
    """Plan 8.15: the kill-rate check is named after mutation.THRESHOLD, not its value."""
    names = mutation.judge(result(8, 2), FUNCTIONS)["checks"]
    assert mutation.KILL_RATE_CHECK in names
    assert not any(ch.isdigit() for name in names for ch in name)


def test_mutant_ids_are_unique_across_files(monkeypatch, tmp_path):
    """9.3 finding: ids restarted at m001 in each file, so two touched files collided."""
    task = tmp_path / "task"
    (task / "solution").mkdir(parents=True)
    (task / "solution" / "solution.patch").write_text(
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
        "diff --git a/b.py b/b.py\n--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-y = 1\n+y = 3\n"
    )
    seen = []
    monkeypatch.setattr(
        mutation, "run_mutants",
        lambda task, adapter, workdir, image, found: seen.extend(found)
        or {"baseline": {}, "mutants": []},
    )  # fmt: skip
    mutation.run(task, None, "/app", "img", {"a.py": "x = 1\n", "b.py": "y = 1\n"})
    ids = [m["id"] for m in seen]
    assert {m["path"] for m in seen} == {"a.py", "b.py"} and len(ids) == len(set(ids))


def test_the_mutant_run_budget_covers_each_mutant_and_a_kill_reads_nothing(tmp_path, monkeypatch):
    task = tmp_path / "task"
    (task / "tests" / "feature" / "tests").mkdir(parents=True)
    (task / "tests" / "feature" / "tests" / "test_f.py").write_text("")
    (task / "tests" / "fail_to_pass.json").write_text('["tests/test_f.py::test_r1_a"]')
    (task / "tests" / "pass_to_pass.json").write_text("[]")
    passing = '<testsuite><testcase classname="tests.test_f" name="test_r1_a"/></testsuite>'
    found = [{"id": f"m{i:03d}", "path": "a.py", "source": "x = 2\n"} for i in range(1, 11)]
    seen = {}

    def docker_run(args, *, timeout, input=None):
        out = Path(next(arg.split(":")[0] for arg in args if arg.endswith(":/out")))
        for name in ("baseline", "m001"):
            (out / f"{name}.xml").write_text(passing)
        seen["timeout"] = timeout
        return subprocess.CompletedProcess(args, mutation.determinism.KILLED, "", "")

    monkeypatch.setattr(mutation.environment, "docker_run", docker_run)
    adapter = SimpleNamespace(TEST_CMD=("python", "-m", "pytest"), TEST_CONFIG="pyproject.toml")
    result = mutation.run_mutants(task, adapter, "/app", "img", found)
    assert result["baseline"] == {"tests/test_f.py::test_r1_a": "missing"}
    assert all(m.get("no_report") for m in result["mutants"])
    assert seen["timeout"] > (len(found) + 1) * mutation.PER_MUTANT_TIMEOUT

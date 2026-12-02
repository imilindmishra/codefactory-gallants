"""7.5a: LLM semantic mutants parsed and validated; survivors triaged by two models, equivalent
only when both agree; scored as G7."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.agents.runner import ScriptedRunner
from factory.gates import semantic

ADAPTER = SimpleNamespace(
    PACKAGE="pkg", SOURCE_DIR="src/pkg", TESTS_DIR="tests", TEST_CONFIG="pyproject.toml",
    VENV_BIN=".venv/bin",
)  # fmt: skip
REF = {
    "src/pkg/core.py": "def f(xs):\n    return [x for x in xs if x > 0]\n",
    "src/pkg/other.py": "Y = 1\n",
}
PATHS = ["src/pkg/core.py"]


def mutant(desc, search, replace, path="src/pkg/core.py"):
    return (
        f"MUTANT: {desc}\nFILE: {path}\n<<<<<<< SEARCH\n{search}\n=======\n{replace}\n"
        ">>>>>>> REPLACE\n"
    )


BOUNDARY = mutant("keeps zero", "if x > 0]", "if x >= 0]")
FLIP = mutant("keeps negatives", "if x > 0]", "if x < 0]")
SAME_AST = mutant("spacing only", "if x > 0]", "if x >  0]")
SPELLED = mutant("same test, other spelling", "if x > 0]", "if 0 < x]")


@pytest.fixture
def task(tmp_path):
    (tmp_path / "instruction.md").write_text("Keep the positive numbers.\n")
    return tmp_path


def execute(killed_ids):
    def run(found):
        for m in found:
            m["killed"] = m["id"] in killed_ids
            m["killed_by"] = ["t::test_r1"] if m["killed"] else []
            del m["source"]
        return {"baseline": {"t::test_r1": "passed"}, "mutants": found}

    return run


def run(task, replies, killed_ids):
    runner = ScriptedRunner(replies)
    return semantic.run(runner, ADAPTER, Path(task), REF, PATHS, execute(killed_ids))


def test_mutants_are_parsed_validated_and_discarded_with_reasons(task):
    reply = "".join([
        BOUNDARY,
        SAME_AST,
        mutant("other file", "Y = 1", "Y = 2", path="src/pkg/other.py"),
        mutant("not there", "nope", "x"),
        "MUTANT: two files\n" + BOUNDARY.split("\n", 1)[1]
        + "FILE: src/pkg/other.py\n<<<<<<< SEARCH\nY = 1\n=======\nY = 3\n>>>>>>> REPLACE\n",
        mutant("tests", "a", "b", path="tests/test_x.py"),
    ])  # fmt: skip
    found, discarded = semantic.propose(ScriptedRunner({"mutant": [reply]}), ADAPTER, "i", REF,
                                        PATHS)  # fmt: skip
    assert [m["id"] for m in found] == ["s001", "s002"]
    assert found[0]["equivalent"] is None and found[0]["line"] == 2 and ">= 0" in found[0]["diff"]
    assert found[1]["equivalent"] == "identical AST"
    assert [d["id"] for d in discarded] == ["s003", "s004", "s005", "s006"]
    assert "not a file the reference changes" in discarded[0]["reason"]
    assert "exactly one file" in discarded[2]["reason"]


EQ = '{"equivalent": true, "reason": "same"}'
NEQ = '{"equivalent": false, "reason": "input [0]"}'


@pytest.mark.parametrize(
    ("a", "b", "equivalent"),
    [(EQ, EQ, True), (EQ, NEQ, False), (NEQ, EQ, False), (EQ, "maybe?", False)],
    ids=["both-agree", "b-disagrees", "a-disagrees", "unparsable"],
)
def test_a_survivor_is_equivalent_only_when_both_models_say_so(task, a, b, equivalent):
    replies = {"mutant": [SPELLED], "triage_a": [a], "triage_b": [b]}
    result = run(task, replies, killed_ids=set())
    (m,) = result["mutants"]
    assert m["triage"]["equivalent"] is equivalent
    assert bool(m["equivalent"]) is equivalent
    # The only mutant: equivalent leaves nothing to score, a real survivor scores 0. Both fail.
    assert not semantic.judge(result)["pass"]


def test_killed_mutants_are_not_triaged_and_the_score_counts_survivors(task):
    reply = "".join([BOUNDARY, FLIP, SPELLED])
    replies = {"mutant": [reply], "triage_a": [NEQ], "triage_b": [NEQ]}  # one survivor triaged
    result = run(task, replies, killed_ids={"s001", "s002"})
    assert [("triage" in m) for m in result["mutants"]] == [False, False, True]
    gate = semantic.judge(result)
    assert not gate["pass"] and gate["scores"] == {"raw": 0.6667, "triaged": 0.6667}
    survivors = gate["checks"]["triaged_kill_rate_at_least_90_percent"]["detail"]["survivors"]
    assert [s["id"] for s in survivors] == ["s003"]


def test_no_valid_mutant_fails(task):
    result = run(task, {"mutant": ["I could not think of any."]}, set())
    assert not semantic.judge(result)["pass"]


def test_the_prompts_exist():
    for name in ("semantic_mutants.md", "mutant_triage.md"):
        assert (semantic.PROMPTS / name).is_file()

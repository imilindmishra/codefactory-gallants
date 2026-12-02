"""7.5a/b: LLM semantic mutants parsed and validated; each triaged by two models when made,
equivalent only when both agree and the mutant survives; recorded, loaded and scored as G7."""

import json
from types import SimpleNamespace

import pytest

from factory.agents.runner import ScriptedRunner
from factory.gates import mutation, semantic

ADAPTER = SimpleNamespace(
    PACKAGE="pkg", SOURCE_DIR="src/pkg", TESTS_DIR="tests", TEST_CONFIG="pyproject.toml",
    VENV_BIN=".venv/bin",
)  # fmt: skip
BASE = {"src/pkg/core.py": "def f(xs):\n    return xs\n", "src/pkg/other.py": "Y = 1\n"}
SOLUTION = (
    "diff --git a/src/pkg/core.py b/src/pkg/core.py\n--- a/src/pkg/core.py\n"
    "+++ b/src/pkg/core.py\n@@ -1,2 +1,2 @@\n def f(xs):\n-    return xs\n"
    "+    return [x for x in xs if x > 0]\n"
)


def mutant(desc, search, replace, path="src/pkg/core.py"):
    return (
        f"MUTANT: {desc}\nFILE: {path}\n<<<<<<< SEARCH\n{search}\n=======\n{replace}\n"
        ">>>>>>> REPLACE\n"
    )


BOUNDARY = mutant("keeps zero", "if x > 0]", "if x >= 0]")
FLIP = mutant("keeps negatives", "if x > 0]", "if x < 0]")
SAME_AST = mutant("spacing only", "if x > 0]", "if x >  0]")
SPELLED = mutant("same test, other spelling", "if x > 0]", "if 0 < x]")
EQ = '{"equivalent": true, "reason": "same"}'
NEQ = '{"equivalent": false, "reason": "input [0]"}'


@pytest.fixture
def task(tmp_path):
    t = tmp_path / "task"
    (t / "solution").mkdir(parents=True)
    (t / "instruction.md").write_text("Keep the positive numbers.\n")
    (t / "solution" / "solution.patch").write_text(SOLUTION)
    return t


def execute(killed_ids):
    def run(found):
        for m in found:
            m["killed"] = m["id"] in killed_ids
            m["killed_by"] = ["t::test_r1"] if m["killed"] else []
            del m["source"]
        return {"baseline": {"t::test_r1": "passed"}, "mutants": found}

    return run


def run(task, replies, killed_ids):
    out = task.parent / "evidence" / "semantic"
    return semantic.run(ScriptedRunner(replies), ADAPTER, task, BASE, out, execute(killed_ids))


def test_mutants_are_parsed_validated_and_discarded_with_reasons():
    ref = {**BASE, "src/pkg/core.py": "def f(xs):\n    return [x for x in xs if x > 0]\n"}
    reply = "".join([
        BOUNDARY,
        SAME_AST,
        mutant("other file", "Y = 1", "Y = 2", path="src/pkg/other.py"),
        mutant("not there", "nope", "x"),
        "MUTANT: two files\n" + BOUNDARY.split("\n", 1)[1]
        + "FILE: src/pkg/other.py\n<<<<<<< SEARCH\nY = 1\n=======\nY = 3\n>>>>>>> REPLACE\n",
        mutant("tests", "a", "b", path="tests/test_x.py"),
    ])  # fmt: skip
    found, discarded = semantic.parse(reply, ADAPTER, ref, ["src/pkg/core.py"])
    assert [m["id"] for m in found] == ["s001", "s002"]
    assert found[0]["equivalent"] is None and found[0]["line"] == 2 and ">= 0" in found[0]["diff"]
    assert found[0]["original"] == "return [x for x in xs if x > 0]"  # what agent B is shown
    assert found[1]["equivalent"] == "identical AST"
    assert [d["id"] for d in discarded] == ["s003", "s004", "s005", "s006"]
    assert "not a file the reference changes" in discarded[0]["reason"]
    assert "exactly one file" in discarded[2]["reason"]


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


def test_a_killed_mutant_keeps_no_equivalence_and_the_score_counts_survivors(task):
    reply = "".join([BOUNDARY, FLIP, SPELLED])
    # Every mutant is triaged when made; the verdict only applies to a survivor.
    replies = {"mutant": [reply], "triage_a": [EQ, NEQ, NEQ], "triage_b": [EQ, NEQ, NEQ]}
    result = run(task, replies, killed_ids={"s001", "s002"})
    assert [m["equivalent"] for m in result["mutants"]] == [None, None, None]
    gate = semantic.judge(result)
    assert not gate["pass"] and gate["scores"] == {"raw": 0.6667, "triaged": 0.6667}
    survivors = gate["checks"]["triaged_kill_rate_at_least_90_percent"]["detail"]["survivors"]
    assert [s["id"] for s in survivors] == ["s003"]


def test_the_record_is_loaded_and_checked_against_its_files(task):
    out = task.parent / "evidence" / "semantic"
    runner = ScriptedRunner({"mutant": [BOUNDARY + SAME_AST], "triage_a": [EQ], "triage_b": [EQ]})
    record = semantic.make(runner, ADAPTER, task, BASE, out)
    assert "triage" in record["mutants"][0] and "triage" not in record["mutants"][1]
    assert semantic.inputs(out) == [
        "semantic/semantic.json", "semantic/s001.py", "semantic/s002.py",
    ]  # fmt: skip
    loaded = semantic.load(out)
    assert [m["id"] for m in loaded] == ["s001", "s002"] and ">= 0" in loaded[0]["source"]
    (out / "s001.py").write_text("tampered\n")
    with pytest.raises(RuntimeError, match="not the file its run recorded"):
        semantic.load(out)
    assert semantic.load(task.parent / "none") == []


def test_g7_counts_semantic_mutants_beside_the_ast_ones(task, monkeypatch):
    """7.5b: one G7 run, one score; a semantic survivor both models call equivalent is
    excluded only because it survived."""
    out = task.parent / "evidence" / "semantic"
    semantic.make(ScriptedRunner({"mutant": [BOUNDARY + SPELLED], "triage_a": [NEQ, EQ],
                                  "triage_b": [NEQ, EQ]}), ADAPTER, task, BASE, out)  # fmt: skip
    seen = []

    def run_mutants(task_, adapter, workdir, image, found):
        seen.extend(m["family"] for m in found)
        # Kill every AST mutant and s001; s002 survives.
        return execute({m["id"] for m in found if m["id"] != "s002"})(found)

    monkeypatch.setattr(mutation, "run_mutants", run_mutants)
    result = mutation.run(task, ADAPTER, "/app", "img", BASE, semantic.load(out))
    assert "semantic" in seen and any(f != "semantic" for f in seen)
    by_id = {m["id"]: m for m in result["mutants"]}
    assert by_id["s002"]["equivalent"] == "both triage models"
    assert by_id["s001"]["equivalent"] is None and by_id["s001"]["killed"]
    gate = mutation.judge(result, {})
    assert gate["scores"]["triaged"] == 1.0 and gate["scores"]["raw"] < 1.0


def test_a_survivor_without_a_verdict_stays_a_survivor():
    m = {"family": "semantic", "killed": False, "equivalent": None}
    semantic.settle([m])
    assert m["equivalent"] is None


def test_no_valid_mutant_fails(task):
    result = run(task, {"mutant": ["I could not think of any."]}, set())
    assert not semantic.judge(result)["pass"]
    record = json.loads((task.parent / "evidence" / "semantic" / "semantic.json").read_text())
    assert record["mutants"] == [] and record["runner"] == "scripted"


def test_the_prompts_exist():
    for name in ("semantic_mutants.md", "mutant_triage.md"):
        assert (semantic.PROMPTS / name).is_file()

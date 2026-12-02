"""8.4, 8.10: every number in the docs is tied by phrase to its evidence (scripts/check_docs.py),
and each bypass the M8 review found is caught."""

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_docs", REPO / "scripts" / "check_docs.py")
check_docs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_docs)


def test_the_committed_docs_pass():
    assert check_docs.problems(REPO) == []


@pytest.fixture
def copy(tmp_path):
    for rel in ("docs", "reports", "factory", "tests", "README.md", "TECHNICAL.md", "PROMPT.md",
                "IMPLEMENTATION_PLAN.md",
                "factory.toml", "pyproject.toml"):  # fmt: skip
        src, dst = REPO / rel, tmp_path / rel
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "golden"))
        else:
            shutil.copy(src, dst)
    return tmp_path


def edit(root, name, old, new):
    p = root / name
    text = p.read_text()
    assert old in text, old
    p.write_text(text.replace(old, new, 1))


BRIEF = "docs/BRIEF.txt"
V = "The verifier resists"


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        # M8 review 1, finding 8, one case each.
        ((BRIEF, V, "Five tasks ship. " + V), "Five has no evidence"),
        ((BRIEF, V, "Ninety percent ship. " + V), "Ninety"),
        ((BRIEF, "collects 2459 tests", "collects 2459tests"), "2459tests has no evidence"),
        ((BRIEF, V, "The 1st verifier resists"), "1st has no evidence"),
        ((BRIEF, V, "1234567 tests. " + V), "1234567 has no"),
        ((BRIEF, "gates G1-G12", "gates G1-G13"), "G13 is not a gate"),
        ((BRIEF, "level L4", "level L9"), "L9 is not a gate or level"),
        (("docs/STACK.txt", "claude-haiku-5-5", "claude-opus-9-9"), "opus-9-9 is not configured"),
        ((BRIEF, "score 0.0 and 1.0", "score -1.0 and 1.0"), "-1.0"),
        ((BRIEF, "score 0.0 and 1.0", "score 1.0 and 0.0"), "1.0 has no evidence"),
        # And the basics.
        ((BRIEF, "collects 2459 tests", "collects 2460 tests"), "2460 has no evidence"),
        (("TECHNICAL.md", "62 quarantined", "63 quarantined"), "63 has no evidence"),
        (("README.md", "Python ≥ 3.12", "Python ≥ 3.11"), "3.11 has no evidence"),
        ((BRIEF, "make verify", "make verify " + "x" * 30), "characters (at most 1024)"),
    ],
    ids=["number-word", "ninety-percent", "unit-attached", "ordinal", "all-digit-not-a-hash",
         "unknown-gate", "unknown-level", "unknown-model", "lost-sign", "swapped-values",
         "changed-number", "technical", "readme", "too-long"],
)  # fmt: skip
def test_the_checker_catches(copy, change, problem):
    edit(copy, *change)
    found = check_docs.problems(copy)
    assert any(problem in p for p in found), found


T = "TECHNICAL.md"
LIMITS = "## Limits\n"


@pytest.mark.parametrize(
    ("added", "problem"),
    [
        # M8 review 2, finding 1 (8.11a): each of these passed the previous checker.
        ("The suite collects\n  9999. All pass.\n", "9999 has no evidence"),
        ("9999. All pass.\n", "9999 has no evidence"),  # at column 0 but out of sequence
        ("A full run takes 3:30 hours.\n", "3 has no evidence"),
        ("See plan 99.9.\n", "plan 99.9 does not exist"),
        ("See PROMPT.md 42.\n", "PROMPT.md 42 does not exist"),
        ("Fixed since commit 0000abc.\n", "0000abc is neither a commit"),
        ("It takes one minute.\n", "one has no evidence"),
        ("A dozen tasks ship.\n", "dozen has no evidence"),
        ("It runs twice.\n", "twice has no evidence"),
        ("Half of them pass.\n", "Half has no evidence"),
        ("It is x10 faster.\n", "x10 has no evidence"),
        ("Accuracy is .95 now.\n", ".95 has no evidence"),
        ("It collects `9999` tests.\n", "9999 has no evidence"),
        ("```\nREPORT: 5 tasks at L6, reward 1.0\n```\n", "5 has no evidence"),
        ("We used o3 for it.\n", "model o3 is not configured"),
        ("And deepseek-v4 too.\n", "model deepseek-v4 is not configured"),
        ("Levels go up to L7s.\n", "L7s has no evidence"),
        ("Gate `G13` too.\n", "G13 is not a gate"),
    ],
    ids=["wrapped-line", "out-of-sequence", "clock-time", "missing-plan-item", "missing-section",
         "fake-hash", "one", "dozen", "twice", "half", "x10", "dot-95", "code-span",
         "fenced-output", "o3", "deepseek", "L7s", "gate-in-code-span"],
)  # fmt: skip
def test_added_text_is_checked(copy, added, problem):
    edit(copy, T, LIMITS, LIMITS + added)
    found = check_docs.problems(copy)
    assert any(problem in p for p in found), found


def test_a_swap_inside_the_map_fails_on_the_values(copy):
    """Swapping both the text and numbers.json phrase still fails: the sources stay in order."""
    edit(copy, BRIEF, "score 0.0 and 1.0", "score 1.0 and 0.0")
    edit(copy, "docs/numbers.json", "agents score 0.0 and 1.0", "agents score 1.0 and 0.0")
    found = check_docs.problems(copy)
    assert any("1.0 but reports/harbor_mechanics.json#nop.reward" in p for p in found), found


def test_changed_evidence_fails(copy):
    probe = json.loads((copy / "reports" / "probe.json").read_text())
    (copy / "reports" / "probe.json").write_text(json.dumps(probe | {"collected": 7}))
    assert any("2459 but reports/probe.json#collected is 7" in p for p in check_docs.problems(copy))


def test_an_exemption_must_name_a_real_test(copy):
    edit(copy, "docs/numbers.json", "test_the_model_table_matches_the_cost_log", "test_nope")
    assert any("names no existing test" in p for p in check_docs.problems(copy))


@pytest.mark.parametrize(
    ("token", "value", "ok"),
    [("$0.09", 0.0944, True), ("90%", 0.9, True), ("five", 5, True), ("0.25.0", "0.25.0", True),
     ("3.12", ">=3.12", True), ("2459", 2460, False), ("-1.0", 1.0, False), ("1.0", True, False)],
)  # fmt: skip
def test_values_compare(token, value, ok):
    assert check_docs.matches(token, value) is ok


# -- 8.11b: sources must actually back the number -----------------------------------------
def add_mapped(root, sentence, sources):
    edit(root, T, LIMITS, LIMITS + sentence + "\n")
    numbers = json.loads((root / "docs" / "numbers.json").read_text())
    numbers[T]["phrases"].append({"phrase": sentence, "sources": sources})
    (root / "docs" / "numbers.json").write_text(json.dumps(numbers))


@pytest.mark.parametrize(
    ("sentence", "sources", "problem"),
    [
        # M8 review 2: 3. A bare spec source passed any number found anywhere in PROMPT.md.
        ("The factory ships 5 tasks.", ["spec:PROMPT.md"], "names the phrase it quotes"),
        ("90% of mutants die.", ["spec:PROMPT.md:at least 90% of mutants die"], "phrase not in"),
        # A phrase that is in the spec but does not hold the number.
        ("Rewards reach 7.0 here.", ["spec:PROMPT.md:gives reward 1.0"], "7.0 but spec"),
        # M8 review 2: 3. Hand-written manual-fix text is not evidence.
        ("It took two runs.", ["reports/manual_fixes.jsonl#0.what"], "hand-written"),
        # M8 review 2: 4. Rounding may not hide the value.
        ("Spend so far: $0.", ["reports/manual_fixes.jsonl#0.cost_usd"], "$0 but"),
    ],
    ids=["bare-spec", "spec-phrase-missing", "spec-phrase-wrong-number", "hand-written-text",
         "rounded-to-zero"],
)  # fmt: skip
def test_a_source_must_really_back_its_number(copy, sentence, sources, problem):
    add_mapped(copy, sentence, sources)
    found = check_docs.problems(copy)
    assert any(problem in p for p in found), found


def test_an_exemption_must_name_the_test_in_its_own_file(copy):
    """M8 review 2: 2. Any test name anywhere used to exempt a section."""
    edit(copy, "docs/numbers.json", "tests/test_technical.py::", "tests/test_docs.py::")
    assert any("names no existing test" in p for p in check_docs.problems(copy))


@pytest.mark.parametrize(
    ("token", "value", "ok"),
    [("$0.09", 0.0944, True), ("$0", 0.0944, False), ("$2", 2.47, False), ("2.47", 2.4714, True),
     ("0", 0.0, True), ("0.0", 0.0, True)],
)  # fmt: skip
def test_rounding_keeps_the_value(token, value, ok):
    assert check_docs.matches(token, value) is ok

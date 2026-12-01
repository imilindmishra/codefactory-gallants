import pytest

from factory import probe

IDS = [
    "tests/test_a.py::test_plain",
    "tests/sub/test_b.py::TestK::test_method[x::y-1]",
    "tests/test_a.py::test_esc[x\\x1b[3~y]",
    "tests/test_a.py::test_skip",
]
JUNIT = """<?xml version="1.0"?><testsuites><testsuite>
<testcase classname="tests.test_a" name="test_plain"/>
<testcase classname="tests.sub.test_b.TestK" name="test_method[x::y-1]">
  <failure message="x"/></testcase>
<testcase classname="tests.test_a" name="test_esc[x\\x1b[3~y]"><error message="x"/></testcase>
<testcase classname="tests.test_a" name="test_skip"><skipped type="pytest.skip"/></testcase>
</testsuite></testsuites>"""


def test_junit_key_matches_pytest_classname_rules():
    assert probe.junit_key(IDS[1]) == ("tests.sub.test_b.TestK", "test_method[x::y-1]")
    assert probe.junit_key(IDS[0]) == ("tests.test_a", "test_plain")


def test_outcomes_from_junit():
    assert probe.outcomes(JUNIT, IDS) == {
        IDS[0]: "passed",
        IDS[1]: "failed",
        IDS[2]: "error",
        IDS[3]: "skipped",
    }


def test_test_absent_from_junit_is_missing():
    got = probe.outcomes(JUNIT, [*IDS, "tests/test_a.py::test_never_ran"])
    assert got["tests/test_a.py::test_never_ran"] == "missing"


def test_unknown_junit_case_is_an_error_not_silently_dropped():
    with pytest.raises(ValueError, match="not in collection"):
        probe.outcomes(JUNIT, IDS[:1])


def test_classify_across_runs():
    runs = [
        {"a": "passed", "b": "passed", "c": "skipped", "d": "failed", "e": "missing"},
        {"a": "passed", "b": "failed", "c": "skipped", "d": "failed", "e": "missing"},
    ]
    assert probe.classify(runs) == {
        "stable": ["a"],
        "skipped": ["c"],
        "flaky": ["b"],
        "failing": ["d", "e"],
    }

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


def test_quarantine_keeps_only_ids_that_also_pass_alone():
    stable = ["f.py::ok", "f.py::needs_other_file", "g.py::lost"]
    alone = {"f.py::ok": "passed", "f.py::needs_other_file": "failed"}
    kept, quarantined = probe.quarantine(stable, alone)
    assert kept == ["f.py::ok"]
    assert set(quarantined) == {"f.py::needs_other_file", "g.py::lost"}
    assert quarantined["f.py::needs_other_file"].endswith("alone it was failed")
    assert quarantined["g.py::lost"].endswith("alone it was missing")
    assert all("collection-dependent" in reason for reason in quarantined.values())


def test_quarantine_never_promotes_a_test_that_only_passes_alone():
    kept, quarantined = probe.quarantine([], {"f.py::flaky_in_suite": "passed"})
    assert kept == [] and quarantined == {}


def test_quarantine_env_removes_tests_that_fail_under_any_variant():
    stable = ["a.py::ok", "a.py::narrow_width", "a.py::lost"]
    variants = {
        "seed-1": {"a.py::ok": "passed", "a.py::narrow_width": "passed", "a.py::lost": "passed"},
        "seed-2": {"a.py::ok": "passed", "a.py::narrow_width": "failed"},
    }
    reruns = {
        "seed-2": {"a.py::ok": "passed", "a.py::narrow_width": "failed", "a.py::lost": "missing"}
    }
    kept, quarantined, flaky = probe.quarantine_env(stable, variants, reruns)
    assert kept == ["a.py::ok"] and flaky == []
    assert quarantined["a.py::narrow_width"].endswith("(seed-2: failed, rerun failed)")
    assert quarantined["a.py::lost"].endswith("(seed-2: missing, rerun missing)")


def test_a_variant_failure_that_does_not_repeat_is_flaky_not_quarantined():
    """M4 suspicion 1: one bad run must not quietly drop a test from every task's regressions."""
    stable = ["a.py::ok", "a.py::once"]
    variants = {"seed-1": {"a.py::ok": "passed", "a.py::once": "failed"}}
    for reruns in ({"seed-1": {"a.py::ok": "passed", "a.py::once": "passed"}}, {}):
        kept, quarantined, flaky = probe.quarantine_env(stable, variants, reruns)
        assert (kept, quarantined, flaky) == (["a.py::ok"], {}, ["a.py::once"])


@pytest.mark.parametrize(
    ("quarantined", "flaky", "ok"),
    [(2, [], True), (3, [], False), (0, ["a.py::x"], False)],
    ids=["at-cap", "over-cap", "flaky"],
)
def test_probe_fails_over_the_quarantine_cap_or_with_a_flake(quarantined, flaky, ok):
    groups = {"failing": [], "flaky": flaky}
    q = {f"a.py::t{i}": "reason" for i in range(quarantined)}
    assert probe.verdict(["a.py::t0"], groups, q, cap=2) is ok


def test_the_real_quarantine_cap_is_configured():
    from pathlib import Path

    from factory import environment

    repo = Path(__file__).resolve().parent.parent
    assert environment.load_config(repo)["probe"]["max_quarantined"] >= 62

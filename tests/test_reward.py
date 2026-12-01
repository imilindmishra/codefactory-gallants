import json

import pytest

from factory import reward

JUNIT = """<testsuites><testsuite>
<testcase classname="tests.test_f" name="test_a"/>
<testcase classname="tests.test_f" name="test_b"><failure/></testcase>
<testcase classname="tests.test_f" name="test_skip"><skipped type="pytest.skip"/></testcase>
<testcase classname="tests.test_f" name="test_xfail"><skipped type="pytest.xfail"/></testcase>
<testcase classname="tests.test_f" name="test_err"><error/></testcase>
<testcase classname="tests.test_old.TestK" name="test_r[1]"/>
<testcase classname="tests.test_old.TestK" name="test_r[2]"><failure/></testcase>
</testsuite></testsuites>"""
F = "tests/test_f.py::"
OK_REG = "tests/test_old.py::TestK::test_r[1]"
BAD_REG = "tests/test_old.py::TestK::test_r[2]"


@pytest.mark.parametrize(
    ("f2p", "p2p", "expected"),
    [
        ([F + "test_a"], [OK_REG], 1.0),
        ([F + "test_a", F + "test_b"], [OK_REG], 0.5),
        ([F + "test_a", F + "test_b", F + "test_skip", F + "test_xfail"], [OK_REG], 0.25),
        ([F + "test_a", F + "test_err", F + "test_missing"], [], 1 / 3),
        ([F + "test_a"], [OK_REG, BAD_REG], 0.0),
        ([F + "test_a"], ["tests/test_old.py::TestK::test_gone"], 0.0),
        ([], [OK_REG], 0.0),
    ],
    ids=[
        "all-pass",
        "half",
        "skip-and-xfail-count-as-failed",
        "error-and-missing-count-as-failed",
        "any-regression-failure-zeroes",
        "missing-regression-zeroes",
        "no-feature-tests-zero",
    ],
)
def test_reward_formula(f2p, p2p, expected):
    assert reward.reward(reward.passed_keys(JUNIT), f2p, p2p) == pytest.approx(expected)


def test_cli_writes_only_reward_txt(tmp_path, capsys):
    (tmp_path / "in").mkdir()
    junit = tmp_path / "in" / "junit.xml"
    junit.write_text(JUNIT)
    (tmp_path / "in" / "f2p.json").write_text(json.dumps([F + "test_a", F + "test_b"]))
    (tmp_path / "in" / "p2p.json").write_text(json.dumps([OK_REG]))
    out = tmp_path / "out"
    out.mkdir()
    args = ["--junit", str(junit), "--fail-to-pass", str(tmp_path / "in" / "f2p.json")]
    args += ["--pass-to-pass", str(tmp_path / "in" / "p2p.json"), "--out", str(out / "reward.txt")]
    assert reward.main(args) == 0
    assert [p.name for p in out.iterdir()] == ["reward.txt"]
    assert (out / "reward.txt").read_text() == "0.5\n"
    assert json.loads(capsys.readouterr().out)["fail_to_pass_failed"] == [F + "test_b"]

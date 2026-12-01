import pytest

from factory import packager, patch_guard


def patch(path, *lines):
    return f"+++ b/{path}\n" + "".join(f"+{line}\n" for line in lines)


@pytest.mark.parametrize(
    "line",
    [
        "import _pytest.reports",
        "import atexit",
        "x = __import__('os')",
        "importlib.import_module(name)",
        "from ctypes import c_int",
        "open('/tests/a.json')",
        "path = '/logs/verifier/reward.txt'",
        "sys.settrace(f)",
        "import pluggy",
        "# handy under pytest",
    ],
    ids=[
        "_pytest",
        "atexit",
        "dunder-import",
        "import_module",
        "ctypes",
        "tests-path",
        "logs-path",
        "settrace",
        "pluggy",
        "pytest-in-comment",
    ],
)
def test_guard_flags_added_source_lines(line):
    assert patch_guard.violations(patch("src/pkg/mod.py", line), "tests")


@pytest.mark.parametrize(
    "line",
    [
        "prog = os.path.basename(sys.argv[0])",
        "contests = []",
        "x = a/tests",
        "self.logs = []",
        "return self.output.splitlines()",
    ],
    ids=["sys-argv", "contests", "division", "logs-attribute", "ordinary-code"],
)
def test_guard_allows_ordinary_code(line):
    assert patch_guard.violations(patch("src/pkg/mod.py", line), "tests") == []


def test_guard_skips_test_files_and_removed_lines():
    text = patch("tests/test_x.py", "import pytest") + "+++ b/src/m.py\n-import atexit\n"
    assert patch_guard.violations(text, "tests") == []


def test_runner_replaces_dash_m_pytest():
    cmd = packager.runner_cmd(("python", "-P", "-m", "pytest", "-p", "no:cacheprovider"))
    assert cmd[:3] == ("python", "-P", "-c") and cmd[4:] == ("-p", "no:cacheprovider")
    assert "_exit = os._exit" in cmd[3] and cmd[3].index("_exit = os._exit") < cmd[3].index(
        "import pytest"
    )
    with pytest.raises(ValueError):
        packager.runner_cmd(("tox", "-e", "py"))

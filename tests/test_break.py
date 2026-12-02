"""9.2 `factory break`: one user-changed line of the reference patch, named by the tests that
catch it. The container run is stubbed; the live proof is in IMPLEMENTATION_PLAN.md."""

import json
from types import SimpleNamespace

import pytest

from factory import cli, environment
from factory.gates import breaker, core, mutation

BASE = {"src/pkg/core.py": "def f(xs):\n    return xs\n", "src/pkg/other.py": "Y = 1\n"}
SOLUTION = (
    "diff --git a/src/pkg/core.py b/src/pkg/core.py\n--- a/src/pkg/core.py\n"
    "+++ b/src/pkg/core.py\n@@ -1,2 +1,3 @@\n def f(xs):\n-    return xs\n"
    "+    xs = list(xs)\n"
    "+    return [x for x in xs if x > 0]\n"
)
ADAPTER = SimpleNamespace(SOURCE_DIR="src/pkg")


def test_the_line_keeps_its_indentation_and_the_diff_shows_one_change():
    m = breaker.mutant(BASE, SOLUTION, "src/pkg/core.py", 3, "return [x for x in xs if x >= 0]")
    assert m["source"].splitlines()[2] == "    return [x for x in xs if x >= 0]"
    assert "-    return [x for x in xs if x > 0]" in m["diff"]
    assert m["id"].startswith("break_") and m["line"] == 3


@pytest.mark.parametrize(
    ("path", "line", "text", "message"),
    [
        ("src/pkg/other.py", 1, "Y = 2", "adds no line to src/pkg/other.py"),
        ("src/pkg/core.py", 1, "def g(xs):", "line 1 of src/pkg/core.py is not one"),
        (
            "src/pkg/core.py",
            3,
            "return [x for x in xs if x > 0]",
            "leaves src/pkg/core.py identical",
        ),
        ("src/pkg/core.py", 3, "return [x for x in", "does not parse"),
    ],
    ids=["file-untouched", "line-not-added", "identical", "syntax-error"],
)
def test_refusals_are_one_line(path, line, text, message):
    with pytest.raises(ValueError, match=message) as exc:
        breaker.mutant(BASE, SOLUTION, path, line, text)
    assert "\n" not in str(exc.value)


def stub(monkeypatch, tmp_path, killed_by, baseline="passed"):
    task = tmp_path / "task"
    (task / "solution").mkdir(parents=True)
    (task / "task.toml").write_text("")
    (task / "solution" / "solution.patch").write_text(SOLUTION)

    def run_mutants(task_, adapter, workdir, image, found):
        assert len(found) == 1 and "x >= 0" in found[0]["source"]
        found[0] |= {"killed": bool(killed_by), "killed_by": killed_by}
        return {"baseline": {"t.py::test_r1_a": baseline}, "mutants": found}

    monkeypatch.setattr(mutation, "run_mutants", run_mutants)
    monkeypatch.setattr(core, "package_image", lambda task_: (0, "", "img"))
    monkeypatch.setattr(environment, "export_files", lambda *a: {
        k: v.encode() for k, v in BASE.items()})  # fmt: skip
    monkeypatch.setattr(environment, "load_adapter", lambda config: ADAPTER)
    monkeypatch.setattr(cli, "_require_evidence_identity", lambda: None)
    return task


ARGS = ["--file", "src/pkg/core.py", "--line", "3", "--replace", "return [x for x in xs if x >= 0]"]


def test_caught_names_each_test_with_its_requirement(monkeypatch, tmp_path, capsys):
    task = stub(monkeypatch, tmp_path, ["t.py::test_r2_zero[a]", "t.py::helper_check"])
    rc = cli.main(["break", str(task), *ARGS, "--evidence-dir", str(tmp_path / "ev")])
    out = capsys.readouterr().out
    assert rc == 0 and out.splitlines()[-1] == "caught"
    assert "R2  t.py::test_r2_zero[a]" in out and "untagged  t.py::helper_check" in out
    record = json.loads(
        (tmp_path / "ev" / "task" / "break" / "src_pkg_core.py_L3.json").read_text()
    )
    assert record["caught_by"][0] == {"test": "t.py::test_r2_zero[a]", "requirement": "R2"}
    assert "provenance" in record


def test_not_caught_exits_one(monkeypatch, tmp_path, capsys):
    task = stub(monkeypatch, tmp_path, [])
    assert cli.main(["break", str(task), *ARGS]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == "not caught"


def test_a_failing_baseline_proves_nothing(monkeypatch, tmp_path):
    task = stub(monkeypatch, tmp_path, [], baseline="failed")
    with pytest.raises(RuntimeError, match="does not pass its feature tests"):
        cli.main(["break", str(task), *ARGS])


def test_a_refused_change_is_a_usage_error(monkeypatch, tmp_path, capsys):
    task = stub(monkeypatch, tmp_path, [])
    assert cli.main(["break", str(task), "--file", "src/pkg/other.py", "--line", "1",
                     "--replace", "Y = 2"]) == 2  # fmt: skip
    assert "adds no line to src/pkg/other.py" in capsys.readouterr().err

"""make reproduce (6.1): the rebuild is compared byte for byte with what ships."""

import json
from pathlib import Path

import pytest

from factory import reproduce

REPO = Path(__file__).resolve().parent.parent


def write_pkg(tasks: Path, name: str, content: str, generated_by: str = "live") -> None:
    (tasks / name).mkdir(parents=True, exist_ok=True)
    (tasks / name / "task.toml").write_text(
        f'[metadata]\nrepository = "r"\ngenerated_by = "{generated_by}"\n'
    )
    (tasks / name / "instruction.md").write_text(content)


@pytest.fixture
def shipped(tmp_path):
    (tmp_path / "factory.toml").write_text("")  # tmp_path is the project root in these tests
    tasks = tmp_path / "output" / "tasks"
    write_pkg(tasks, "a", "A")
    write_pkg(tasks, "b", "B")
    write_selection(tmp_path / "reports", 2)  # the default run writes to the root reports/
    return tasks


def write_selection(reports: Path, k: int) -> None:
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "selection.json").write_text(json.dumps({"k": k, "selected": []}))


def rebuild_with(monkeypatch, packages: dict[str, str], generated_by: str = "live"):
    """Stub generate: the rebuild writes exactly these packages into the scratch dir."""
    from factory.stages import generate

    calls = []

    def fake_generate(root, runner, *, tasks, out_dir, evidence_dir, reports_dir):
        calls.append({"tasks": tasks, "out": out_dir, "runner": runner})
        for name, content in packages.items():
            write_pkg(out_dir, name, content, generated_by=generated_by)
        return {"shipped": list(packages), "funnel": {}}

    monkeypatch.setattr(generate, "generate", fake_generate)
    return calls


def test_an_identical_rebuild_is_ok(shipped, tmp_path, monkeypatch):
    calls = rebuild_with(monkeypatch, {"a": "A", "b": "B"})
    ok, line, detail = reproduce.run(tmp_path, shipped, tmp_path / "build" / "r", "runner")
    assert ok and line.startswith("REPRODUCE: OK 2 packages identical")
    assert calls[0]["tasks"] == 2 and calls[0]["out"] == tmp_path / "build" / "r" / "tasks"
    assert (tmp_path / "build" / "r" / "reproduce.json").exists()


@pytest.mark.parametrize(
    ("rebuilt", "problem"),
    [
        ({"a": "A", "b": "B changed"}, "b differs"),
        ({"a": "A"}, "b was not rebuilt"),
        ({"a": "A", "b": "B", "c": "C"}, "c was rebuilt but does not ship"),
    ],
    ids=["one-byte-differs", "missing", "extra"],
)
def test_any_difference_fails(shipped, tmp_path, monkeypatch, rebuilt, problem):
    rebuild_with(monkeypatch, rebuilt)
    ok, line, _ = reproduce.run(tmp_path, shipped, tmp_path / "build" / "r", "runner")
    assert not ok and line.startswith("REPRODUCE: FAIL") and problem in line


def test_nothing_shipped_fails_without_running(tmp_path, monkeypatch):
    (tmp_path / "factory.toml").write_text("")
    calls = rebuild_with(monkeypatch, {})
    ok, line, _ = reproduce.run(tmp_path, tmp_path / "none", tmp_path / "build" / "r", "runner")
    assert not ok and "nothing ships" in line and calls == []


def test_the_cli_replays_from_cache_only_and_scratch_stays_under_build(monkeypatch, capsys):
    """The reproduction never calls a model: its runner is replay-only."""
    from factory import cli

    seen = {}

    def fake_run(root, tasks_dir, scratch, runner, reports_dir=None):
        seen["replay"], seen["scratch"] = runner.replay, scratch
        return True, "REPRODUCE: OK 1 packages identical (replay)", {}

    monkeypatch.setattr(reproduce, "run", fake_run)
    monkeypatch.setattr(reproduce, "selection_file", lambda *a: Path("selection.json"))
    monkeypatch.chdir(REPO)
    assert cli.main(["reproduce"]) == 0
    assert seen["replay"] is True and seen["scratch"] == REPO / "build" / "reproduce"
    assert cli.main(["reproduce", "--scratch", "reports"]) == 2  # never deletes outside build/


def test_a_replayed_rebuild_of_a_live_package_matches(shipped, tmp_path, monkeypatch):
    """M6 review 1 (6.4): only the runner name differs, and that line is not compared."""
    rebuild_with(monkeypatch, {"a": "A", "b": "B"}, generated_by="replay")
    ok, line, _ = reproduce.run(tmp_path, shipped, tmp_path / "build" / "r", "runner")
    assert ok, line


def test_any_other_task_toml_change_still_differs(shipped, tmp_path, monkeypatch):
    rebuild_with(monkeypatch, {"a": "A", "b": "B"})
    toml = shipped / "a" / "task.toml"
    toml.write_text(toml.read_text().replace('repository = "r"', 'repository = "elsewhere"'))
    ok, line, _ = reproduce.run(tmp_path, shipped, tmp_path / "build" / "r", "runner")
    assert not ok and "a differs" in line


@pytest.mark.parametrize("scratch", ["build", "build/..", "build/../output", "buildings", "/tmp/x"])
def test_the_scratch_dir_must_resolve_strictly_inside_build(tmp_path, scratch):
    """M6 review 2: `build/..` would have deleted the repo root."""
    with pytest.raises(ValueError, match="inside build/"):
        reproduce.safe_scratch(tmp_path, Path(scratch))
    assert reproduce.safe_scratch(tmp_path, Path("build/r")) == (tmp_path / "build" / "r").resolve()


def test_the_rebuild_asks_for_the_task_count_the_shipped_run_asked_for(
    shipped, tmp_path, monkeypatch
):
    """M6 review suspicion 1: a run that asked for 5 and shipped 2 is replayed asking for 5."""
    calls = rebuild_with(monkeypatch, {"a": "A", "b": "B"})
    write_selection(tmp_path / "reports", 5)
    reproduce.run(tmp_path, shipped, tmp_path / "build" / "r", "runner")
    assert calls[0]["tasks"] == 5


# -- 7.14: the reproduced run's own selection, and a scratch dir that cannot eat it ----------
@pytest.fixture
def other_run(tmp_path):
    """A run with a non-default tasks dir (build/live1/tasks) and its reports beside it; the
    root reports/ holds a different run's selection, which must not be read."""
    (tmp_path / "factory.toml").write_text("")
    tasks = tmp_path / "build" / "live1" / "tasks"
    write_pkg(tasks, "a", "A")
    write_selection(tmp_path / "build" / "live1" / "reports", 3)
    write_selection(tmp_path / "reports", 9)
    return tasks


def test_a_non_default_run_is_reproduced_with_its_own_selection(other_run, tmp_path, monkeypatch):
    calls = rebuild_with(monkeypatch, {"a": "A"})
    ok, line, _ = reproduce.run(tmp_path, other_run, tmp_path / "build" / "r", "runner")
    assert ok, line
    assert calls[0]["tasks"] == 3  # build/live1/reports, not the root reports/ (k=9)


def test_reports_dir_overrides_and_a_missing_selection_fails(other_run, tmp_path, monkeypatch):
    calls = rebuild_with(monkeypatch, {"a": "A"})
    write_selection(tmp_path / "elsewhere", 4)
    reproduce.run(tmp_path, other_run, tmp_path / "build" / "r", "runner", tmp_path / "elsewhere")
    assert calls[-1]["tasks"] == 4
    (tmp_path / "build" / "live1" / "reports" / "selection.json").unlink()
    ok, line, _ = reproduce.run(tmp_path, other_run, tmp_path / "build" / "r", "runner")
    assert not ok and "no selection.json" in line and len(calls) == 1  # no fallback to k=9


@pytest.mark.parametrize("scratch", ["build/live1", "build/live1/tasks"])
def test_a_scratch_dir_that_holds_the_tasks_dir_is_refused(
    other_run, tmp_path, monkeypatch, scratch
):
    calls = rebuild_with(monkeypatch, {"a": "A"})
    ok, line, _ = reproduce.run(tmp_path, other_run, tmp_path / scratch, "runner")
    assert not ok and "contains the tasks dir" in line and calls == []
    assert (other_run / "a" / "task.toml").exists()  # nothing was deleted


def test_a_symlinked_build_dir_is_refused(tmp_path):
    """7.16 (M6 review 2, suspicion 2): build/ pointing elsewhere would delete outside the repo."""
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "r").mkdir(parents=True)
    root = tmp_path / "repo"
    root.mkdir()
    (root / "build").symlink_to(elsewhere)
    with pytest.raises(ValueError, match="build/ is a symlink"):
        reproduce.safe_scratch(root, Path("build/r"))
    assert (elsewhere / "r").exists()


def stop_at_budget(monkeypatch, packages, used, funnel):
    """Stub generate: write packages and reports like a replay of a budget-stopped run, then
    end in the cache miss at the call the budget never made."""
    from factory.agents.runner import CacheMiss
    from factory.stages import generate

    def fake_generate(root, runner, *, tasks, out_dir, evidence_dir, reports_dir):
        for name, content in packages.items():
            write_pkg(out_dir, name, content)
        reports_dir.mkdir(parents=True, exist_ok=True)
        (reports_dir / "cache_used.json").write_text(json.dumps(used))
        (reports_dir / "funnel.json").write_text(json.dumps(funnel | {"aborted": "CacheMiss"}))
        raise CacheMiss("replay mode: no cached answer for role wrong_impl (key 89f8)")

    monkeypatch.setattr(generate, "generate", fake_generate)


LIVE_FUNNEL = {"passed": {"gates": 2}, "rejected": {"gates": 6}, "repair_rounds": 3}


@pytest.mark.parametrize(
    ("aborted", "used", "funnel", "ok"),
    [
        ("BudgetExceeded: spent 24.68", {"x": "1"}, LIVE_FUNNEL, True),
        ("BudgetExceeded: spent 24.68", {"x": "1", "y": "2"}, LIVE_FUNNEL, False),  # other replies
        ("BudgetExceeded: spent 24.68", {"x": "1"}, LIVE_FUNNEL | {"repair_rounds": 2}, False),
        (None, {"x": "1"}, LIVE_FUNNEL, False),  # the shipped run was not stopped by its budget
    ],
)
def test_a_budget_stopped_run_replays_to_the_same_stop(
    shipped, tmp_path, monkeypatch, aborted, used, funnel, ok
):
    reports = tmp_path / "reports"
    (reports / "cache_used.json").write_text(json.dumps({"x": "1"}))
    (reports / "funnel.json").write_text(json.dumps(LIVE_FUNNEL | {"aborted": aborted}))
    stop_at_budget(monkeypatch, {"a": "A", "b": "B"}, used, funnel)
    got, line, _ = reproduce.run(tmp_path, shipped, tmp_path / "build" / "r", "runner")
    assert got is ok, line
    assert line.startswith("REPRODUCE: OK 2 packages identical" if ok else "REPRODUCE: FAIL")

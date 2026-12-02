"""make reproduce (6.1): the rebuild is compared byte for byte with what ships."""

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
    return tasks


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

    def fake_run(root, tasks_dir, scratch, runner):
        seen["replay"], seen["scratch"] = runner.replay, scratch
        return True, "REPRODUCE: OK 1 packages identical (replay)", {}

    monkeypatch.setattr(reproduce, "run", fake_run)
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
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "selection.json").write_text('{"k": 5}')
    reproduce.run(tmp_path, shipped, tmp_path / "build" / "r", "runner")
    assert calls[0]["tasks"] == 5

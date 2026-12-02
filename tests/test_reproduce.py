"""make reproduce (6.1): the rebuild is compared byte for byte with what ships."""

from pathlib import Path

import pytest

from factory import reproduce

REPO = Path(__file__).resolve().parent.parent


def write_pkg(tasks: Path, name: str, content: str) -> None:
    (tasks / name).mkdir(parents=True, exist_ok=True)
    (tasks / name / "task.toml").write_text("[metadata]\n")
    (tasks / name / "instruction.md").write_text(content)


@pytest.fixture
def shipped(tmp_path):
    tasks = tmp_path / "output" / "tasks"
    write_pkg(tasks, "a", "A")
    write_pkg(tasks, "b", "B")
    return tasks


def rebuild_with(monkeypatch, packages: dict[str, str]):
    """Stub generate: the rebuild writes exactly these packages into the scratch dir."""
    from factory.stages import generate

    calls = []

    def fake_generate(root, runner, *, tasks, out_dir, evidence_dir, reports_dir):
        calls.append({"tasks": tasks, "out": out_dir, "runner": runner})
        for name, content in packages.items():
            write_pkg(out_dir, name, content)
        return {"shipped": list(packages), "funnel": {}}

    monkeypatch.setattr(generate, "generate", fake_generate)
    return calls


def test_an_identical_rebuild_is_ok(shipped, tmp_path, monkeypatch):
    calls = rebuild_with(monkeypatch, {"a": "A", "b": "B"})
    ok, line, detail = reproduce.run(REPO, shipped, tmp_path / "build" / "r", "runner")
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
    ok, line, _ = reproduce.run(REPO, shipped, tmp_path / "build" / "r", "runner")
    assert not ok and line.startswith("REPRODUCE: FAIL") and problem in line


def test_nothing_shipped_fails_without_running(tmp_path, monkeypatch):
    calls = rebuild_with(monkeypatch, {})
    ok, line, _ = reproduce.run(REPO, tmp_path / "none", tmp_path / "build" / "r", "runner")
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

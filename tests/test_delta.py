"""Fresh-run delta (6.3): what differs between two runs, stated plainly."""

import json
from pathlib import Path

from factory import delta


def make_run(root: Path, *, cards, shipped, gates=None, passed=None, reasons=(), runner="live"):
    (root / "reports" / "novelty").mkdir(parents=True)
    for i, title in enumerate(cards):
        (root / "reports" / "novelty" / f"c{i}.json").write_text(
            json.dumps({"card": {"title": title}})
        )
    (root / "reports" / "funnel.json").write_text(
        json.dumps({"passed": passed or {"gates": len(shipped)}, "rejected": {}, "runner": "live"})
    )
    (root / "reports" / "rejections.json").write_text(
        json.dumps([{"stage": "gates", "reasons": [r]} for r in reasons])
    )
    for name, content in shipped.items():
        (root / "tasks" / name).mkdir(parents=True)
        (root / "tasks" / name / "task.toml").write_text(
            f'[metadata]\nrepository = "r"\ngenerated_by = "{runner}"\n'
        )
        (root / "tasks" / name / "instruction.md").write_text(content)
        ev = root / "evidence" / name
        ev.mkdir(parents=True)
        (ev / "certificate.json").write_text(json.dumps({"level": "L4"}))
        for gate, ok in (gates or {}).get(name, {"G1": True}).items():
            (ev / f"{gate}.json").write_text(json.dumps({"pass": ok}))
    return root


def test_identical_runs_are_reported_identical_with_the_statement(tmp_path):
    a = make_run(tmp_path / "a", cards=["X"], shipped={"t": "same"})
    b = make_run(tmp_path / "b", cards=["X"], shipped={"t": "same"})
    data, text = delta.report(a, b)
    assert data["identical"] and "identical" in text
    assert "Gates on shipped packages are designed to be repeatable" in text
    assert "LLM generations are\nnot" in text or "LLM generations are not" in text.replace(
        "\n", " "
    )


def test_differences_between_generations_are_listed(tmp_path):
    a = make_run(tmp_path / "a", cards=["X", "Y"], shipped={"t1": "a", "t2": "x"}, reasons=["r1"])
    b = make_run(tmp_path / "b", cards=["X", "Z"], shipped={"t1": "a", "t2": "y", "t3": "z"})
    d = delta.report(a, b)[0]["delta"]
    assert d["cards_only_in_a"] == ["Y"] and d["cards_only_in_b"] == ["Z"]
    assert d["shipped_only_in_b"] == ["t3"] and d["same_name_different_package"] == ["t2"]
    assert d["rejection_reasons_only_in_a"] == ["gates: r1"] and d["funnel_differs"]


def test_the_same_package_with_different_gate_results_is_called_not_repeatable(tmp_path):
    a = make_run(tmp_path / "a", cards=["X"], shipped={"t": "s"}, gates={"t": {"G2": True}})
    b = make_run(tmp_path / "b", cards=["X"], shipped={"t": "s"}, gates={"t": {"G2": False}})
    data, text = delta.report(a, b)
    assert data["delta"]["same_package_different_gates"] == ["t"]
    assert "**Not repeatable:**" in text


def test_cli_writes_the_report(tmp_path, monkeypatch, capsys):
    from factory import cli

    make_run(tmp_path / "a", cards=["X"], shipped={"t": "s"})
    make_run(tmp_path / "b", cards=["X"], shipped={"t": "s"})
    (tmp_path / "factory.toml").write_text("")
    monkeypatch.chdir(tmp_path)
    assert cli.main(["delta", "a", "b", "--out", "out/delta.md"]) == 0
    assert "DELTA: identical" in capsys.readouterr().out
    assert (tmp_path / "out" / "delta.md").exists() and (tmp_path / "out" / "delta.json").exists()


def test_a_directory_that_is_not_a_run_is_refused(tmp_path, monkeypatch, capsys):
    """M6 review: `factory delta docker tests` printed `identical`."""
    from factory import cli

    make_run(tmp_path / "a", cards=["X"], shipped={"t": "s"})
    (tmp_path / "docs").mkdir()
    (tmp_path / "factory.toml").write_text("")
    monkeypatch.chdir(tmp_path)
    assert cli.main(["delta", "a", "docs"]) == 2
    assert "docs is not a generation run" in capsys.readouterr().err


def test_the_statement_says_what_the_report_shows():
    assert "designed to be repeatable" in delta.STATEMENT
    assert "only for packages both runs shipped with the same tree hash" in delta.STATEMENT


def test_a_live_run_and_its_replay_are_compared_package_by_package(tmp_path):
    """7.15 (M6 review 2: 3): task.toml names the runner; nothing else differs, so the delta
    reports the same packages, not every package as changed."""
    a = make_run(tmp_path / "a", cards=["X"], shipped={"t": "same"}, runner="live")
    b = make_run(tmp_path / "b", cards=["X"], shipped={"t": "same"}, runner="replay")
    data, _ = delta.report(a, b)
    assert data["identical"], data
    c = make_run(tmp_path / "c", cards=["X"], shipped={"t": "other"}, runner="replay")
    assert not delta.report(a, c)[0]["identical"]  # real content still differs


def test_a_real_generate_layout_is_read_from_output(tmp_path):
    """`generate` writes output/tasks and output/evidence beside reports/: the delta must see
    those packages (it read <run>/tasks and listed nothing shipped for two live runs)."""
    a = make_run(tmp_path / "a", cards=["X"], shipped={"t": "one"})
    b = make_run(tmp_path / "b", cards=["X"], shipped={})
    (b / "output").mkdir()
    make_run(tmp_path / "tmp", cards=[], shipped={"u": "two"})
    for d in ("tasks", "evidence"):
        (tmp_path / "tmp" / d).rename(b / "output" / d)
    data, _ = delta.report(a, b)
    assert list(delta.summary(b)["shipped"]) == ["u"]
    assert not data["identical"]

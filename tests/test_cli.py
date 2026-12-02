import re
from pathlib import Path

import pytest

from factory.cli import build_parser, main, milestone_table

REPO = Path(__file__).resolve().parent.parent

PLAN = """\
**M0 Bootstrap**
- [x] 0.1 done thing
- [ ] 0.2 open thing that mentions BLOCKED.md and needs-key
  Accept note that is not an item
**M3 Generation**
- [ ] 3.8 needs-key: live model
- [ ] 3.9 blocked: see BLOCKED.md
- [x] 3.1 built
- [X] 3.2 built, capital X
"""


def test_milestone_table_counts_each_state():
    m0, m3 = milestone_table(PLAN)
    assert (m0["id"], m0["title"]) == ("M0", "Bootstrap")
    assert (m0["done"], m0["open"], m0["needs_key"], m0["blocked"]) == (1, 1, 0, 0)
    assert (m3["done"], m3["open"], m3["needs_key"], m3["blocked"]) == (2, 0, 1, 1)


def test_status_finds_project_root_from_a_subdirectory(capsys, monkeypatch):
    monkeypatch.chdir(REPO / "tests")
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "M0 Bootstrap" in out and "latest evidence" in out


def test_unknown_command_is_rejected():
    with pytest.raises(SystemExit) as exc:
        main(["no-such-command"])
    assert exc.value.code == 2


def test_outside_a_project_is_one_line_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["status"]) == 2
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "factory.toml" in err and "Traceback" not in err


def test_missing_plan_is_one_line_exit_2(tmp_path, monkeypatch, capsys):
    (tmp_path / "factory.toml").write_text("")
    monkeypatch.chdir(tmp_path)
    assert main(["status"]) == 2
    assert "IMPLEMENTATION_PLAN.md" in capsys.readouterr().err


def test_version_and_help_work_outside_a_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for flag in ("--version", "--help"):
        with pytest.raises(SystemExit) as exc:
            main([flag])
        assert exc.value.code == 0


def test_pipeline_code_names_no_target_repository():
    """Hard rule 5: repo specifics live in factory/adapters/<repo>.py, config and prompts."""
    assert "click" not in build_parser().description.lower()
    offenders = [
        str(p.relative_to(REPO))
        for p in (REPO / "factory").rglob("*.py")
        if "adapters" not in p.parts and re.search(r"\bclick\b", p.read_text(), re.I)
    ]
    assert offenders == []


def test_pipeline_code_uses_no_repo_api_names_the_adapter_declares():
    """Hard rule 5, wider: API names the adapter lists (banned test calls, calls that wrap
    output, width settings) appear only in the adapter, never in generic pipeline code."""
    from factory.adapters import click as adapter

    names = [
        n
        for group in ("BANNED_TEST_CALLS", "WRAPPING_CALLS", "WIDTH_SETTINGS")
        for n in getattr(adapter, group)
        # ALL-CAPS names are OS environment variables (COLUMNS), not repo API: G4 must set them.
        if len(n) > 6 and not n.isupper()
    ]
    offenders = [
        f"{p.relative_to(REPO)}: {n}"
        for p in (REPO / "factory").rglob("*.py")
        if "adapters" not in p.parts
        for n in names
        if n in p.read_text()
    ]
    assert offenders == []


def test_agents_md_stays_under_80_lines():
    """PROMPT.md section 2: keep AGENTS.md under 80 lines; it is not a diary."""
    assert len((REPO / "AGENTS.md").read_text().splitlines()) < 80

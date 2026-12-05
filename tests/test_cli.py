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


def test_outside_a_project_is_one_line_exit_2(monkeypatch, capsys):
    # "/" rather than tmp_path: the pipeline container puts TMPDIR inside the repo (6.5).
    monkeypatch.chdir("/")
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
    targets = sorted(
        p.stem for p in (REPO / "factory" / "adapters").glob("*.py") if p.stem != "__init__"
    )
    assert not any(t in build_parser().description.lower() for t in targets)
    offenders = [
        f"{p.relative_to(REPO)}: {t}"
        for p in (REPO / "factory").rglob("*.py")
        if "adapters" not in p.parts
        for t in targets
        if re.search(rf"\b{t}\b", p.read_text(), re.I)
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


@pytest.mark.parametrize(
    ("commit", "words"),
    [("a" * 40 + "+dirty", "is dirty"), ("unknown", "is unknown"), ("", "is missing")],
    ids=["dirty", "no-git", "missing"],
)
def test_evidence_writing_commands_refuse_an_identity_that_could_never_count(
    monkeypatch, capsys, tmp_path, commit, words
):
    """M4 review 5, finding 3 (4.27): refuse up front instead of writing void evidence."""
    from factory.evidence import provenance

    monkeypatch.setattr(
        provenance, "factory_identity", lambda repo=None: {"factory_commit": commit}
    )
    monkeypatch.chdir(REPO)
    task = tmp_path / "pkg"
    task.mkdir()
    (task / "task.toml").write_text("")
    assert main(["validate", str(task), "--gates", "G1", "--evidence-dir", str(tmp_path)]) == 2
    assert main(["generate", "--scripted", "tests/fixtures/pipeline/golden_replies.json"]) == 2
    err = capsys.readouterr().err
    assert err.count(words) == 2 and "would never count" in err
    assert provenance.evidence_problem({"factory_commit": "c" * 40}) is None


def test_git_in_a_root_container_on_the_bind_mounted_repo_names_the_commit():
    """M4 review 5, finding 3: git refuses ("dubious ownership") without safe.directory."""
    import subprocess

    from factory import environment

    image, _ = environment.ensure_images(REPO)
    script = (
        "cp /repo/factory/evidence/provenance.py /tmp/p.py && cd /tmp && python -c "
        "\"import pathlib, p; print(p.factory_identity(pathlib.Path('/repo'))['factory_commit'])\""
    )
    common = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    # A linked worktree's .git file points into the main repo's .git: mount it where it says.
    extra = ["-v", f"{common}:{common}:ro"] if (REPO / ".git").is_file() else []
    out = subprocess.run(
        ["docker", "run", "--rm", "-v", f"{REPO}:/repo:ro", *extra, image, "bash", "-c", script],
        capture_output=True,
        text=True,
    )
    head = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True
    )
    assert out.stdout.strip().removesuffix("+dirty") == head.stdout.strip(), out.stderr

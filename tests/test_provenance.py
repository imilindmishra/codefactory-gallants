import json
import re
from pathlib import Path

import pytest

from factory import cli
from factory.evidence import provenance
from factory.gates import core

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def package(tmp_path):
    task = tmp_path / "pkg" / "demo"
    (task / "tests").mkdir(parents=True)
    (task / "task.toml").write_text("[metadata]\n")
    (task / "tests" / "test.sh").write_text("#!/bin/bash\n")
    (task / "tests" / "test.sh").chmod(0o755)
    return task


@pytest.mark.parametrize(
    "edit",
    [
        lambda t: (t / "task.toml").write_text("[metadata]\nx = 1\n"),
        lambda t: (t / "tests" / "test.sh").chmod(0o644),
        lambda t: (t / "task.toml").rename(t / "task2.toml"),
        lambda t: (t / "tests" / "extra.json").write_text("[]"),
    ],
    ids=["content", "executable-bit", "rename", "new-file"],
)
def test_tree_hash_changes_with_any_edit(package, edit):
    before = provenance.tree_sha256(package)
    assert provenance.tree_sha256(package) == before  # stable when nothing changes
    edit(package)
    assert provenance.tree_sha256(package) != before


def test_factory_identity_names_commit_and_source():
    ident = provenance.factory_identity()
    if (REPO / ".git").exists():
        assert re.fullmatch(r"[0-9a-f]{40}(\+dirty)?", ident["factory_commit"])
    else:  # a copy without git (tarball, clean export): the commit cannot be known
        assert ident["factory_commit"] == "unknown"
    assert re.fullmatch(r"[0-9a-f]{64}", ident["factory_source_sha256"])


def write_evidence(evidence, name, task):
    (evidence / name).write_text(json.dumps({"provenance": provenance.provenance(task)}))


def test_package_edited_after_its_evidence_makes_that_evidence_stale(
    package, tmp_path, clean_identity
):
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    write_evidence(evidence, "G2_nop.json", package)
    (evidence / "no_provenance.json").write_text("{}")
    assert provenance.stale_evidence(package, evidence) == ["no_provenance.json"]
    (package / "tests" / "test.sh").write_text("#!/bin/bash\necho 1 > /logs/verifier/reward.txt\n")
    assert provenance.stale_evidence(package, evidence) == ["G2_nop.json", "no_provenance.json"]


def test_validate_fails_on_evidence_from_an_edited_package(
    package, tmp_path, monkeypatch, capsys, clean_identity
):
    root = tmp_path / "root"
    root.mkdir()
    (root / "factory.toml").write_text(
        '[repo]\nadapter = "click"\n[environment]\nworkdir = "/app"\n'
    )
    evidence = root / "ev" / package.name
    evidence.mkdir(parents=True)
    write_evidence(evidence, "G2.json", package)  # G2 ran on the original package
    (package / "task.toml").write_text("[metadata]\nedited = true\n")  # then it changed
    monkeypatch.setattr(
        core, "g1", lambda task, adapter, workdir: {"gate": "G1", "pass": True, "checks": {}}
    )
    monkeypatch.chdir(root)
    assert cli.main(["validate", str(package), "--gates", "G1", "--evidence-dir", "ev"]) == 1
    out = capsys.readouterr().out
    assert "G1: PASS" in out and "STALE:" in out and "G2.json" in out
    g1 = json.loads((evidence / "G1.json").read_text())
    assert g1["provenance"]["package_sha256"] == provenance.tree_sha256(package)


def test_provenance_names_what_generated_the_package(package):
    (package / "task.toml").write_text('[metadata]\ngenerated_by = "scripted"\n')
    assert provenance.provenance(package)["generated_by"] == "scripted"
    (package / "task.toml").write_text("[metadata]\n")
    assert provenance.provenance(package)["generated_by"] == "unknown"


@pytest.fixture
def repo(tmp_path):
    """A committed git repo with a file in every CODE_PATHS entry and in reports/."""
    import subprocess

    root = tmp_path / "repo"
    for rel in [*MUST_COUNT, "reports"]:
        path = root / rel
        if ("." in Path(rel).name and rel != "cache/llm") or rel == "Makefile":  # a file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n")
        else:
            path.mkdir(parents=True, exist_ok=True)
            (path / "f.txt").write_text("x\n")
    (root / ".gitignore").write_text("__pycache__/\n")

    def git(*args):
        subprocess.run(
            ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "base")
    return root


def edited(root, rel):
    path = root / rel
    target = path if path.is_file() else path / "f.txt"
    target.write_text("changed\n")


def test_clean_repo_is_not_dirty(repo):
    assert not provenance.factory_identity(repo)["factory_commit"].endswith("+dirty")


# Everything that produces evidence (spelled out here, not read from CODE_PATHS).
MUST_COUNT = (
    "factory",
    "factory.toml",
    "targets/*/factory.toml",
    "pyproject.toml",
    "constraints.txt",
    "Makefile",
    "tests/fixtures",
    "cache/llm",
)


@pytest.mark.parametrize("rel", MUST_COUNT)
def test_a_change_under_each_code_path_is_dirty(repo, rel):
    """M4 review 2, finding 6: fixtures, the LLM cache and the Makefile produce evidence too."""
    edited(repo, rel)
    assert provenance.factory_identity(repo)["factory_commit"].endswith("+dirty")


def test_untracked_files_in_code_paths_are_dirty_but_ignored_ones_and_evidence_are_not(repo):
    (repo / "reports" / "f.txt").write_text("rewritten evidence\n")
    (repo / "reports" / "new.json").write_text("{}")
    (repo / "factory" / "__pycache__").mkdir()
    (repo / "factory" / "__pycache__" / "m.pyc").write_text("")
    assert not provenance.factory_identity(repo)["factory_commit"].endswith("+dirty")
    (repo / "factory" / "new_module.py").write_text("x = 1\n")  # changes source_sha256 too
    assert provenance.factory_identity(repo)["factory_commit"].endswith("+dirty")


def test_a_live_runs_own_cache_writes_do_not_make_it_dirty(repo):
    """M4 review 4, finding 2: AgentRunner writes cache/llm/<key>.json during generate."""
    (repo / "cache" / "llm" / "new-call.json").write_text("{}")
    (repo / "cache" / "llm" / "sub").mkdir()
    (repo / "cache" / "llm" / "sub" / "x.json").write_text("{}")
    assert not provenance.factory_identity(repo)["factory_commit"].endswith("+dirty")
    edited(repo, "cache/llm")  # rewriting a committed reply still counts
    assert provenance.factory_identity(repo)["factory_commit"].endswith("+dirty")


@pytest.mark.parametrize(
    ("rel", "counts"),
    [
        ("factory/prompts/wrong.md", True),
        ("factory/gates/x.py", True),
        ("factory.toml", True),
        ("constraints.txt", True),
        ("Makefile", False),
        ("pyproject.toml", False),
        ("tests/fixtures/f.txt", False),
        ("cache/llm/run.json", False),
        ("reports/f.txt", False),
    ],
)
def test_source_hash_is_what_produces_evidence_without_git(repo, rel, counts):
    """4.24 widened it to every code path; M4 review 5 showed that made every Makefile or fixture
    edit void all shipped evidence. Code, prompts, config and the lock count; nothing else."""
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("one\n")
    before = provenance.source_sha256(repo)
    path.write_text("two\n")
    assert (provenance.source_sha256(repo) != before) is counts
    (repo / "factory" / "__pycache__").mkdir(exist_ok=True)
    (repo / "factory" / "__pycache__" / "m.pyc").write_text("x")
    after = provenance.source_sha256(repo)
    (repo / "factory" / "__pycache__" / "m.pyc").write_text("y")
    assert provenance.source_sha256(repo) == after


@pytest.mark.parametrize("commit", [None, "unknown", "c" * 40 + "+dirty", "not-a-sha"])
def test_evidence_without_a_real_clean_commit_is_not_fresh(tmp_path, commit):
    prov = {"package_sha256": "p", "factory_source_sha256": "s"}
    if commit is not None:
        prov["factory_commit"] = commit
    assert not provenance.fresh(prov, "p", tmp_path, "s")
    assert provenance.fresh(prov | {"factory_commit": "c" * 40}, "p", tmp_path, "s")

import json
import re

import pytest

from factory import cli
from factory.evidence import provenance
from factory.gates import core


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
    assert re.fullmatch(r"[0-9a-f]{40}(\+dirty)?", ident["factory_commit"])
    assert re.fullmatch(r"[0-9a-f]{64}", ident["factory_source_sha256"])


def write_evidence(evidence, name, task):
    (evidence / name).write_text(json.dumps({"provenance": provenance.provenance(task)}))


def test_package_edited_after_its_evidence_makes_that_evidence_stale(package, tmp_path):
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    write_evidence(evidence, "G2_nop.json", package)
    (evidence / "no_provenance.json").write_text("{}")
    assert provenance.stale_evidence(package, evidence) == ["no_provenance.json"]
    (package / "tests" / "test.sh").write_text("#!/bin/bash\necho 1 > /logs/verifier/reward.txt\n")
    assert provenance.stale_evidence(package, evidence) == ["G2_nop.json", "no_provenance.json"]


def test_validate_fails_on_evidence_from_an_edited_package(package, tmp_path, monkeypatch, capsys):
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


def test_dirty_means_code_or_config_changed_not_evidence(monkeypatch):
    """Rewriting reports/ while gates run must not label the factory +dirty."""
    from types import SimpleNamespace

    asked = []

    def fake_git(cmd, **kw):
        asked.append(cmd)
        if "rev-parse" in cmd:
            return SimpleNamespace(returncode=0, stdout="a" * 40 + "\n")
        scoped = "--" in cmd and set(cmd[cmd.index("--") + 1 :]) == set(provenance.CODE_PATHS)
        return SimpleNamespace(returncode=0, stdout="" if scoped else " M reports/x.json\n")

    monkeypatch.setattr(provenance.subprocess, "run", fake_git)
    assert provenance.factory_identity()["factory_commit"] == "a" * 40
    assert {"factory", "factory.toml"} <= set(provenance.CODE_PATHS)

"""Tie evidence to what produced it: the exact package and the exact factory code."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tomllib
from pathlib import Path

FACTORY = Path(__file__).resolve().parent.parent


def tree_sha256(root: Path) -> str:
    """SHA-256 over every file under root: relative path, executable bit and content."""
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        executable = "x" if path.stat().st_mode & 0o111 else "-"
        digest.update(f"{rel}\0{executable}\0".encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


# What produces evidence: the code, its config, the fixtures and recorded replies it replays
# (golden task, scripted runs, the LLM cache) and the build entry points. Evidence under reports/
# is not here: rewriting it does not make the factory that writes it dirty.
CODE_PATHS = (
    "factory",
    "factory.toml",
    # Other targets' configs (plan 9.1); their reports/ beside them are evidence, not code.
    "targets/*/factory.toml",
    "pyproject.toml",
    "constraints.txt",
    "Makefile",
    "tests/fixtures",
    "cache/llm",
)


# Replay data a live run adds itself (one file per new model call): new files here do not make
# the factory dirty, or a live run would discard its own evidence (M4 review 4). Edits to
# committed cache files still do.
RUN_WRITES = "cache/llm"

# What a gate's verdict depends on beyond the package and its declared inputs: the factory's code
# and prompts, its config and the locked dependencies. Not the Makefile, pyproject tool sections
# or fixtures: they reach evidence through the package hash or not at all, and hashing them made
# every build or fixture edit void all shipped evidence (M4 review 5).
SOURCE_PATHS = ("factory", "factory.toml", "constraints.txt")


def factory_identity(repo: Path = FACTORY.parent) -> dict:
    """The factory commit (+dirty if anything under CODE_PATHS differs from it, including new
    untracked files there; `unknown` without git) and source_sha256, the hash of everything
    under CODE_PATHS, which stays meaningful even without git."""

    def git(*args: str) -> str:
        # safe.directory: as root in a container on a bind-mounted repo, git otherwise refuses
        # ("dubious ownership") and the commit would read `unknown` (M4 review 5).
        cmd = ["git", "-c", f"safe.directory={repo}", "-C", str(repo), *args]
        p = subprocess.run(cmd, capture_output=True, text=True)
        return p.stdout.strip() if p.returncode == 0 else ""

    commit = git("rev-parse", "HEAD") or "unknown"
    changes = git("status", "--porcelain", "--untracked-files=all", "--", *CODE_PATHS)
    if any(not line.startswith(f"?? {RUN_WRITES}/") for line in changes.splitlines()):
        commit += "+dirty"
    return {"factory_commit": commit, "factory_source_sha256": source_sha256()}


def evidence_problem(identity: dict) -> str | None:
    """Why evidence made now could never count (fresh() rejects it), or None. Commands that
    write evidence refuse to start rather than spend a run on results that are void."""
    commit = str(identity.get("factory_commit", ""))
    if commit.endswith("+dirty"):
        return (
            f"the factory is dirty ({commit}): commit everything under {', '.join(CODE_PATHS)}"
            " first; evidence made now would never count"
        )
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        return (
            f"the factory commit is {commit or 'missing'} (no git, or git refused the repo):"
            " evidence made now would never count"
        )
    return None


def source_sha256(root: Path = FACTORY.parent) -> str:
    """Hash of everything under SOURCE_PATHS (code, prompts, config, locked dependencies) except
    bytecode, read from disk, so it means the same with or without git."""
    source = hashlib.sha256()
    files = []
    for rel in SOURCE_PATHS:
        path = root / rel
        if not path.exists():
            continue
        files += [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()]
    for path in sorted(files):
        name = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts or name.endswith(".pyc"):
            continue
        source.update(name.encode() + b"\0")
        source.update(hashlib.sha256(path.read_bytes()).digest())
    return source.hexdigest()


def provenance(task: Path) -> dict:
    """Which package (by content), which factory code, and what wrote the package."""
    try:
        meta = tomllib.loads((task / "task.toml").read_text()).get("metadata", {})
    except (OSError, tomllib.TOMLDecodeError):
        meta = {}
    return {
        "package": task.name,
        "package_sha256": tree_sha256(task),
        "generated_by": meta.get("generated_by", "unknown"),
        **factory_identity(),
    }


def input_hashes(evidence_dir: Path, paths: list[str]) -> dict[str, str | None]:
    """SHA-256 of evidence inputs that live outside the package (e.g. G6's wrong patches),
    keyed by path relative to the evidence dir; None for a missing file."""
    out = {}
    for rel in paths:
        path = evidence_dir / rel
        out[rel] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    return out


def fresh(prov: dict, package_sha256: str, evidence_dir: Path, source: str | None = None) -> bool:
    """Evidence counts only for this package, only if this factory code (source: the current
    source_sha256 by default) produced it, and only while its recorded inputs are unchanged.
    Results from older, newer or uncommitted gate code never count (M4 review 6), nor results
    made while anything under CODE_PATHS was uncommitted (`+dirty`) or without git."""
    inputs = prov.get("inputs") or {}
    return (
        # Uncommitted code, config, fixtures or recorded replies made it (M4 review 3): such
        # evidence names a commit that did not produce it, so it never counts.
        # A missing or `unknown` commit (no git) names nothing that can be checked out.
        re.fullmatch(r"[0-9a-f]{40}", str(prov.get("factory_commit", ""))) is not None
        and prov.get("package_sha256") == package_sha256
        and prov.get("factory_source_sha256") == (source or source_sha256())
        and input_hashes(evidence_dir, list(inputs)) == inputs
    )


def stale_evidence(task: Path, evidence_dir: Path) -> list[str]:
    """Evidence files in evidence_dir not produced from this exact package and inputs."""
    current, source = tree_sha256(task), source_sha256()
    stale = []
    for path in sorted(evidence_dir.glob("*.json")):
        try:
            prov = json.loads(path.read_text()).get("provenance", {})
        except (json.JSONDecodeError, AttributeError):
            prov = {}
        if not isinstance(prov, dict) or not fresh(prov, current, evidence_dir, source):
            stale.append(path.name)
    return stale

"""Tie evidence to what produced it: the exact package and the exact factory code."""

from __future__ import annotations

import hashlib
import json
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


def factory_identity() -> dict:
    """The factory commit (with +dirty if the tree has uncommitted changes) and a hash of the
    factory's own Python source, which stays meaningful even without git."""
    repo = FACTORY.parent

    def git(*args: str) -> str:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
        return p.stdout.strip() if p.returncode == 0 else ""

    commit = git("rev-parse", "HEAD") or "unknown"
    if git("status", "--porcelain", "--untracked-files=no"):
        commit += "+dirty"
    source = hashlib.sha256()
    for path in sorted(FACTORY.rglob("*.py")):
        source.update(path.relative_to(FACTORY).as_posix().encode() + b"\0")
        source.update(hashlib.sha256(path.read_bytes()).digest())
    return {"factory_commit": commit, "factory_source_sha256": source.hexdigest()}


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


def stale_evidence(task: Path, evidence_dir: Path) -> list[str]:
    """Evidence files in evidence_dir that were not produced from this exact package."""
    current = tree_sha256(task)
    stale = []
    for path in sorted(evidence_dir.glob("*.json")):
        try:
            recorded = json.loads(path.read_text()).get("provenance", {}).get("package_sha256")
        except (json.JSONDecodeError, AttributeError):
            recorded = None
        if recorded != current:
            stale.append(path.name)
    return stale

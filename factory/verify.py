"""`make verify` (PROMPT.md 4, 5.3): re-run every deterministic gate on the shipped packages with
no API keys, replaying wrong implementations from their saved patches and mutants from the
reference patch, and print one line: `FACTORY_VERIFY: PASS tasks=N min_level=Lk` or
`FACTORY_VERIFY: FAIL <reasons>`.

Gate evidence is written to a scratch copy of the evidence directory, so verifying never changes
the tree. A run's recorded LLM cache entries (`cache_used.json`, 4.28) must each be committed
with the recorded SHA-256.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

GATES = ["G1", "G2", "G3", "G4", "G5", "G6", "G7"]


def _no_api_keys(config: dict) -> None:
    """Verification may not depend on a model: every provider's key variable is removed and
    the runner may only replay."""
    for provider in config.get("providers", {}).values():
        if key := provider.get("api_key_env"):
            os.environ.pop(key, None)
    os.environ["FACTORY_REPLAY"] = "1"


def cache_problems(root: Path, reports_dir: Path) -> list[str]:
    """Each recorded cache entry must be committed, with the recorded content."""
    problems = []
    for record in sorted(reports_dir.rglob("cache_used.json")):
        for rel, sha in json.loads(record.read_text()).items():
            tracked = (
                subprocess.run(
                    ["git", "-C", str(root), "ls-files", "--error-unmatch", rel],
                    capture_output=True,
                ).returncode
                == 0
            )
            path = root / rel
            if not tracked:
                problems.append(f"cache entry {rel} is not committed")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != sha:
                problems.append(f"cache entry {rel} differs from the run that used it")
    return problems


def selection(root: Path, tasks: list[Path], evidence: Path, k: int, config: dict) -> dict:
    from factory import environment
    from factory.stages import select

    adapter = environment.load_adapter(config)
    image, _ = environment.ensure_images(root)
    raw = environment.export_files(image, config["environment"]["workdir"], [adapter.SOURCE_DIR])
    base = {key: value.decode("utf-8", "replace") for key, value in raw.items()}
    min_distance = config.get("select", {}).get("min_jaccard_distance", 0.5)
    return select.run(tasks, base, evidence, k=k, min_distance=min_distance)


def run(root: Path, tasks_dir: Path, evidence_root: Path, expect: int) -> tuple[bool, str]:
    from factory import environment
    from factory.evidence import provenance
    from factory.gates import core, levels

    config = environment.load_config(root)
    _no_api_keys(config)
    reasons: list[str] = []
    if problem := provenance.evidence_problem(provenance.factory_identity()):
        return False, f"FACTORY_VERIFY: FAIL {problem}"
    tasks = sorted(p for p in tasks_dir.glob("*") if (p / "task.toml").is_file())
    if len(tasks) != expect:
        reasons.append(f"found {len(tasks)} tasks in {tasks_dir}, expected {expect}")
    found_levels: list[int] = []
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "evidence"
        if evidence_root.is_dir():
            shutil.copytree(evidence_root, scratch)
        scratch.mkdir(exist_ok=True)
        for task in tasks:
            results, _ = core.validate(root, task, GATES, scratch)
            cert = levels.certify(task, scratch / task.name)
            failed = [r["gate"] for r in results if not r["pass"]]
            found_levels.append(int(cert["level"][1:]) if cert["level"] else -1)
            if not cert["ships"]:
                reasons.append(f"{task.name} level {cert['level']} (failed {','.join(failed)})")
        # Only a selection ships (M5 review 1): every shipped package must be selected, and
        # together they must make a full selection of `expect` independent tasks.
        if tasks and not reasons:
            chosen = selection(root, tasks, scratch, expect, config)
            unselected = [t.name for t in tasks if t.name not in chosen["selected"]]
            for name in unselected:
                why = "; ".join(chosen["rejected"].get(name, ["not selected"]))
                reasons.append(f"{name} is not selected ({why})")
            if not chosen["enough"] and not unselected:
                reasons.append(f"selection has {len(chosen['selected'])} of {expect} tasks")
    reasons += cache_problems(root, root / "reports")
    min_level = min(found_levels) if found_levels else None
    if reasons:
        return False, "FACTORY_VERIFY: FAIL " + "; ".join(reasons)
    return True, f"FACTORY_VERIFY: PASS tasks={len(tasks)} min_level=L{min_level}"

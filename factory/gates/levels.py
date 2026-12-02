"""Levels and certificate.json (PROMPT.md section 5).

A task earns the highest level whose gates, and every lower level's gates, all pass. Only
gate results produced for this exact package by this exact factory source count: a missing or
stale gate file is "not passed". Shipped tasks need SHIP_LEVEL or higher. G11 is a badge and
G12 advisory; neither changes the level.
"""

from __future__ import annotations

import json
from pathlib import Path

from factory.evidence import provenance
from factory.gates import redteam, trace, wrong_impl

LEVELS = (
    (0, ("G1",)),
    (1, ("G2", "G3")),
    (2, ("G4",)),
    (3, ("G5",)),
    (4, ("G6", "G7")),
    (5, ("G8",)),
    (6, ("G9", "G10")),
)
BADGE, ADVISORY = "G11", "G12"
SHIP_LEVEL = 4


def level(passed: dict[str, bool]) -> int | None:
    """Highest level whose gates and all lower levels' gates passed; None below L0."""
    earned = None
    for lvl, gates in LEVELS:
        if not all(passed.get(g) for g in gates):
            break
        earned = lvl
    return earned


def required_inputs(task: Path, gate: str) -> set[str] | None:
    """Evidence files outside the package a gate's verdict depends on; its result counts only
    if it recorded exactly these (with their hashes, which fresh() then checks)."""
    if gate == "G5":
        return set(trace.INPUTS)
    if gate == "G10":
        return set(redteam.INPUTS)  # the adaptive red-team record G10 judged (7.6)
    if gate == "G6":
        # No instruction.md means no NEW requirements to have wrong patches for (and G1 fails).
        return set(wrong_impl.inputs(task)) if (task / "instruction.md").exists() else set()
    return None


def gate_results(task: Path, evidence: Path) -> dict[str, dict]:
    """Each gate's result file for this package; stale files are reported, never counted. A
    gate whose recorded inputs are not the ones it depends on is stale too (M4 review 2). An
    unreadable G1-G10 file raises; an unreadable badge or advisory file is marked "unreadable"."""
    current, source = provenance.tree_sha256(task), provenance.source_sha256()
    results = {}
    for n in range(1, 13):
        path = evidence / f"G{n}.json"
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text())
            if not isinstance(data, dict):
                raise ValueError(f"{path.name} is not a JSON object")
        except (OSError, UnicodeDecodeError, ValueError):
            if f"G{n}" not in (BADGE, ADVISORY):
                raise  # a gate that sets the level: an unreadable file stops the card (8.7)
            # Badge and advisory never change the level: unreadable is shown, nothing more (8.14).
            results[f"G{n}"] = {"pass": False, "stale": True, "unreadable": True, "file": path.name}
            continue
        prov = data.get("provenance", {})
        required = required_inputs(task, f"G{n}")
        fresh = provenance.fresh(prov, current, evidence, source) and (
            required is None or set(prov.get("inputs") or {}) == required
        )
        results[f"G{n}"] = {
            "pass": bool(data.get("pass")) and fresh,
            "stale": not fresh,
            "file": path.name,
        }
    return results


def certify(task: Path, evidence: Path) -> dict:
    results = gate_results(task, evidence)
    passed = {g: r["pass"] for g, r in results.items()}
    earned = level(passed)
    g7 = json.loads((evidence / "G7.json").read_text()) if (evidence / "G7.json").exists() else {}
    cert = {
        "task": task.name,
        "level": f"L{earned}" if earned is not None else None,
        "ships": earned is not None and earned >= SHIP_LEVEL,
        "gates": results,
        "badge": results.get(BADGE, {}).get("pass", False),
        "advisory": results.get(ADVISORY),
        "mutation_scores": g7.get("scores"),
        "provenance": provenance.provenance(task),
    }
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "certificate.json").write_text(json.dumps(cert, indent=1, sort_keys=True) + "\n")
    return cert

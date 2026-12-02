"""Levels and certificates: planted failures."""

import json

import pytest

from factory.evidence import provenance
from factory.gates import levels, trace

ALL = {f"G{n}": True for n in range(1, 13)}
SOURCE = provenance.source_sha256()


@pytest.mark.parametrize(
    ("passed", "expected"),
    [
        ({**ALL, "G8": False}, 4),
        ({**ALL, "G1": False}, None),
        ({**ALL, "G3": False}, 0),
        ({**ALL, "G4": False}, 1),
        ({**ALL, "G5": False}, 2),
        ({**ALL, "G7": False}, 3),
        ({**ALL, "G10": False}, 5),
        (ALL, 6),
        ({**ALL, "G11": False, "G12": False}, 6),
        ({}, None),
    ],
    ids=[
        "l4",
        "no-preflight",
        "l0",
        "l1-higher-gates-cannot-skip",
        "l2",
        "l3-g7-fails",
        "l5",
        "l6",
        "badge-and-advisory-do-not-count",
        "nothing-run",
    ],
)
def test_level_is_the_highest_unbroken_level(passed, expected):
    assert levels.level(passed) == expected


def write_gate(evidence, gate, ok, sha, source=None):
    prov = {
        "package_sha256": sha,
        "factory_source_sha256": source or SOURCE,
        "factory_commit": "c" * 40,
    }
    if gate == "G5":  # G5 records the G2/G3 evidence it judged from
        prov["inputs"] = provenance.input_hashes(evidence, trace.INPUTS)
    (evidence / f"{gate}.json").write_text(
        json.dumps(
            {
                "gate": gate,
                "pass": ok,
                "provenance": prov,
            }
        )
    )


@pytest.fixture
def package(tmp_path):
    task = tmp_path / "pkg"
    task.mkdir()
    (task / "task.toml").write_text("[metadata]\n")
    return task


def test_certificate_ships_only_at_l4_and_from_this_packages_evidence(package, tmp_path):
    evidence = tmp_path / "ev"
    evidence.mkdir()
    sha = provenance.tree_sha256(package)
    for n in range(1, 8):
        write_gate(evidence, f"G{n}", True, sha)
    cert = levels.certify(package, evidence)
    assert cert["level"] == "L4" and cert["ships"]
    assert json.loads((evidence / "certificate.json").read_text())["level"] == "L4"
    write_gate(evidence, "G7", True, "0" * 64)  # stale: another package's result
    cert = levels.certify(package, evidence)
    assert cert["level"] == "L3" and not cert["ships"] and cert["gates"]["G7"]["stale"]


def test_a_failed_gate_below_stops_the_level(package, tmp_path):
    evidence = tmp_path / "ev"
    evidence.mkdir()
    sha = provenance.tree_sha256(package)
    for n in range(1, 8):
        write_gate(evidence, f"G{n}", n != 2, sha)
    assert levels.certify(package, evidence)["level"] == "L0"


def test_results_from_other_factory_code_are_stale(package, tmp_path, clean_identity):
    """M4 review 6: golden results came from four commits and one uncommitted source hash."""
    evidence = tmp_path / "ev"
    evidence.mkdir()
    sha = provenance.tree_sha256(package)
    for n in range(1, 8):
        write_gate(evidence, f"G{n}", True, sha)
    assert levels.certify(package, evidence)["level"] == "L4"
    write_gate(evidence, "G5", True, sha, source="0" * 64)  # older or uncommitted gate code
    cert = levels.certify(package, evidence)
    assert cert["level"] == "L2" and cert["gates"]["G5"]["stale"] and not cert["ships"]
    assert provenance.stale_evidence(package, evidence) == ["G5.json"]


def full_evidence(package, evidence):
    """G1-G7 for a package with one NEW requirement, its wrong patch and G2/G3 files."""
    (package / "instruction.md").write_text("## Requirements\n\n- **R1 (NEW).** A thing.\n")
    (evidence / "wrong").mkdir(parents=True)
    (evidence / "wrong" / "R1.patch").write_text("wrong\n")
    for name in trace.INPUTS:
        (evidence / name).write_text('{"run": 1}')
    sha = provenance.tree_sha256(package)
    for n in range(1, 8):
        write_gate(evidence, f"G{n}", True, sha)
    g6 = json.loads((evidence / "G6.json").read_text())
    g6["provenance"]["inputs"] = provenance.input_hashes(evidence, ["wrong/R1.patch"])
    (evidence / "G6.json").write_text(json.dumps(g6))
    return sha


def test_a_g6_result_without_its_wrong_patch_inputs_is_stale(package, tmp_path):
    """M4 review 2, finding 4: deleting `inputs` from G6.json brought L4 back."""
    evidence = tmp_path / "ev"
    full_evidence(package, evidence)
    assert levels.certify(package, evidence)["level"] == "L4"
    g6 = json.loads((evidence / "G6.json").read_text())
    g6["provenance"].pop("inputs")
    (evidence / "G6.json").write_text(json.dumps(g6))
    cert = levels.certify(package, evidence)
    assert cert["level"] == "L3" and cert["gates"]["G6"]["stale"]


def test_rerunning_g2_after_g5_makes_g5_stale(package, tmp_path):
    """M4 review 2, finding 5: G5 judged from G2/G3 files that may change after it ran."""
    evidence = tmp_path / "ev"
    full_evidence(package, evidence)
    assert levels.certify(package, evidence)["level"] == "L4"
    (evidence / "G2_nop.json").write_text('{"run": 2}')
    cert = levels.certify(package, evidence)
    assert cert["level"] == "L2" and cert["gates"]["G5"]["stale"]


def test_results_made_by_a_dirty_factory_never_count(package, tmp_path, clean_identity):
    """M4 review 3, finding 3: `+dirty` was a label nothing read."""
    evidence = tmp_path / "ev"
    full_evidence(package, evidence)
    assert levels.certify(package, evidence)["level"] == "L4"
    for n in range(1, 8):
        path = evidence / f"G{n}.json"
        data = json.loads(path.read_text())
        data["provenance"]["factory_commit"] = "a" * 40 + "+dirty"
        path.write_text(json.dumps(data))
    cert = levels.certify(package, evidence)
    assert cert["level"] is None and all(g["stale"] for g in cert["gates"].values())

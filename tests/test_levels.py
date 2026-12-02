"""Levels and certificates: planted failures."""

import json

import pytest

from factory.evidence import provenance
from factory.gates import levels

ALL = {f"G{n}": True for n in range(1, 13)}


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


def write_gate(evidence, gate, ok, sha):
    (evidence / f"{gate}.json").write_text(
        json.dumps({"gate": gate, "pass": ok, "provenance": {"package_sha256": sha}})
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

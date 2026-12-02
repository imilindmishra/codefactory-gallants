"""8.4: docs/BRIEF.txt and docs/STACK.txt stay within 1,024 characters and every number in them
matches the evidence file docs/numbers.json names (scripts/check_docs.py)."""

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_docs", REPO / "scripts" / "check_docs.py")
check_docs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_docs)


def test_the_committed_docs_pass():
    assert check_docs.problems(REPO) == []


@pytest.fixture
def copy(tmp_path):
    for rel in ("docs", "reports/probe.json", "reports/harbor_mechanics.json"):
        src, dst = REPO / rel, tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if src.is_dir() else shutil.copy)(src, dst)
    return tmp_path


def edit(root, name, old, new):
    p = root / "docs" / name
    p.write_text(p.read_text().replace(old, new))


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda r: edit(r, "BRIEF.txt", "2459 tests", "2460 tests"), "2460 has no evidence"),
        (lambda r: edit(r, "BRIEF.txt", "make verify", "make verify " + "x" * 30), "characters"),
        (lambda r: edit(r, "STACK.txt", "Python.", "Python 3.99."), "3.99 has no evidence"),
        (lambda r: (r / "reports" / "probe.json").write_text(json.dumps(
            json.loads((REPO / "reports" / "probe.json").read_text()) | {"collected": 7})),
         "2459 but reports/probe.json#collected is 7"),
    ],
    ids=["unbacked-number", "too-long", "new-number", "evidence-changed"],
)  # fmt: skip
def test_the_checker_catches(copy, change, problem):
    change(copy)
    assert any(problem in p for p in check_docs.problems(copy)), check_docs.problems(copy)


def test_identifiers_are_not_numbers():
    text = "G1-G12 at L4, R2, claude-sonnet-5-5, commit cf19179e8e2f, but 42 and 0.5 are."
    assert check_docs.numbers(text) == {"42", "0.5"}

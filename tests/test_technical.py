"""8.3: TECHNICAL.md has every section the plan names, the verifier ceiling, and cost figures that
match reports/cost.jsonl."""

import json
import subprocess
from collections import defaultdict
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
TEXT = (REPO / "TECHNICAL.md").read_text()


def test_every_section_the_plan_names():
    for heading in ("Design", "Assumptions", "Reused components", "Models and agents used",
                    "Variation strategy", "Limits", "Manual fixes"):  # fmt: skip
        assert f"## {heading}" in TEXT, heading


def test_the_verifier_ceiling_names_its_layers():
    limits = TEXT.split("## Limits", 1)[1]
    for words in ("inside the pytest process", "patch guard", "os._exit", "/tests",
                  "G10 is the detection"):  # fmt: skip
        assert words in limits, words


def table_rows(text: str) -> list[list[str]]:
    """Every data row of the "Models and agents used" table, whatever it says (M8 review 2: 2)."""
    section = text.split("## Models and agents used", 1)[1].split("\n## ", 1)[0]
    rows = [[c.strip() for c in line.strip().strip("|").split("|")]
            for line in section.splitlines() if line.startswith("|")]  # fmt: skip
    return [r for r in rows[2:]]  # past the header and the |---| line


def cost_log():
    from factory.evidence import spend

    entries, usd = defaultdict(int), defaultdict(float)
    for d in spend.rows(REPO / "reports" / "cost.jsonl"):  # validated (8.12)
        entries[(d["role"], d["model"])] += 1
        usd[(d["role"], d["model"])] += d["cost_usd"]
    return entries, usd


def table_problems(text: str) -> list[str]:
    """Each row is a (role, model) pair from reports/cost.jsonl with its entries and cost, every
    pair has a row, and the total row is the log's total. Any other row is a problem."""
    entries, usd = cost_log()
    problems, seen = [], set()
    for row in table_rows(text):
        if len(row) != 4:
            problems.append(f"malformed row {row}")
            continue
        role, model, n, cost = row
        if role == "total" and model == "":
            if (n, cost) != (str(sum(entries.values())), f"{sum(usd.values()):.2f}"):
                problems.append(f"total {n}, {cost} is not the log's")
            continue
        key = (role.split()[0], model)
        if key not in entries:
            problems.append(f"row {row} is not in the cost log")
        elif (n, cost) != (str(entries[key]), f"{usd[key]:.2f}"):
            problems.append(
                f"row {row} says {n}, {cost}; the log says {entries[key]}, {usd[key]:.2f}"
            )
        seen.add(key)
    problems += [f"{key} is missing from the table" for key in sorted(set(entries) - seen)]
    return problems


def test_the_model_table_matches_the_cost_log():
    """No number without evidence (PROMPT.md 8.3): each row is what reports/cost.jsonl says."""
    assert table_problems(TEXT) == []


@pytest.mark.parametrize(
    "extra",
    ["| redteam (G10) | Sonnet | 40 | 12.00 |", "| Total incl. fixes | | 999 | 99.99 |",
     "| spec | claude-sonnet-5-5 | 3 | 0.02 |"],
    ids=["unknown-model", "made-up-total", "duplicate-row"],
)  # fmt: skip
def test_an_added_table_row_fails(extra):
    """M8 review 2: 2. Rows the old check could not see (any model, any label) are checked."""
    marker = "| total | |"
    assert table_problems(TEXT.replace(marker, extra + "\n" + marker, 1))


def test_manual_fixes_match_the_log():
    """Every manual fix in reports/manual_fixes.jsonl is listed, by date and file."""
    log = REPO / "reports" / "manual_fixes.jsonl"
    fixes = TEXT.split("## Manual fixes", 1)[1]
    rows = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    assert ("None." in fixes) == (not rows)
    for row in rows:
        assert row["date"] in fixes and row["file"] in fixes


# The cost log as committed when rows began to name their writer (8.8): every row without a
# `source` must be one of these, unchanged (M8 review 2: 12; no hard-coded count).
LEGACY_COMMIT = "9d64bb4"


def test_the_cost_log_is_machine_written():
    """M8 review 1: 7. A row typed in by hand once stood here; spend that no code logged goes to
    reports/manual_fixes.jsonl. New rows name their writer; older ones must be byte-identical to
    a row in the log as committed at LEGACY_COMMIT."""
    lines = (REPO / "reports" / "cost.jsonl").read_text().splitlines()
    committed = subprocess.run(
        ["git", "-C", str(REPO), "show", f"{LEGACY_COMMIT}:reports/cost.jsonl"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()  # fmt: skip
    for line in lines:
        row = json.loads(line)
        assert set(row) >= {"role", "model", "cost_usd", "cache_key"}
        assert not str(row.get("label", "")).startswith("correction")
        if "source" in row:
            assert row["source"] in ("runner", "advisory")
        else:
            assert line in committed, f"a row without a writer that was not in {LEGACY_COMMIT}"

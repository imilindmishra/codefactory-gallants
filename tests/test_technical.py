"""8.3: TECHNICAL.md has every section the plan names, the verifier ceiling, and cost figures that
match reports/cost.jsonl."""

import json
import re
from collections import defaultdict
from pathlib import Path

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


def test_the_model_table_matches_the_cost_log():
    """No number without evidence (PROMPT.md 8.3): each row is what reports/cost.jsonl says."""
    entries, usd = defaultdict(int), defaultdict(float)
    for line in (REPO / "reports" / "cost.jsonl").read_text().splitlines():
        d = json.loads(line)
        entries[(d["role"], d["model"])] += 1
        usd[(d["role"], d["model"])] += d["cost_usd"]
    rows = re.findall(
        r"^\| ([a-z0-9_]+)[^|]*\| (claude-[a-z0-9-]+) \| (\d+) \| ([\d.]+) \|", TEXT, re.M
    )
    assert {(r, m) for r, m, _, _ in rows} == set(entries)
    for role, model, n, cost in rows:
        assert int(n) == entries[(role, model)] and float(cost) == round(usd[(role, model)], 2)
    total = re.search(r"^\| total \| \| (\d+) \| ([\d.]+) \|", TEXT, re.M)
    assert int(total[1]) == sum(entries.values()) and float(total[2]) == round(sum(usd.values()), 2)


def test_manual_fixes_match_the_log():
    """Every manual fix in reports/manual_fixes.jsonl is listed, by date and file."""
    log = REPO / "reports" / "manual_fixes.jsonl"
    fixes = TEXT.split("## Manual fixes", 1)[1]
    rows = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    assert ("None." in fixes) == (not rows)
    for row in rows:
        assert row["date"] in fixes and row["file"] in fixes


def test_the_cost_log_is_machine_written():
    """M8 review 1: 7. A row typed in by hand once stood here; spend that no code logged goes to
    reports/manual_fixes.jsonl. Rows written since then name their writer; the 71 before it
    are the runner's and advisory's own format and none is a correction."""
    rows = [json.loads(line) for line in (REPO / "reports" / "cost.jsonl").read_text().splitlines()]
    legacy = 71
    assert all(set(r) >= {"role", "model", "cost_usd", "cache_key"} for r in rows)
    assert not any(str(r.get("label", "")).startswith("correction") for r in rows)
    assert all(r.get("source") in ("runner", "advisory") for r in rows[legacy:])

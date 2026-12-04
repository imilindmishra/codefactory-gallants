"""Refresh the numbers in TECHNICAL.md's "Models and agents used" table from reports/cost.jsonl
(the table test, tests/test_technical.py, fails after any live run until this is run).

Usage: python scripts/cost_table.py
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_technical import cost_log  # noqa: E402


def main() -> None:
    path = ROOT / "TECHNICAL.md"
    entries, usd = cost_log()

    def row(match: re.Match) -> str:
        cells = [c.strip() for c in match.group(0).strip().strip("|").split("|")]
        role, model = cells[0], cells[1]
        if role == "total" and model == "":
            return f"| total | | {sum(entries.values())} | {sum(usd.values()):.2f} |"
        key = (role.split()[0], model)
        if key not in entries:
            return match.group(0)
        return f"| {role} | {model} | {entries[key]} | {usd[key]:.2f} |"

    head, rest = path.read_text().split("## Models and agents used", 1)
    section, tail = rest.split("\n## ", 1)
    section = re.sub(r"^\|(?! Role)(?! ---).*\|$", row, section, flags=re.M)
    path.write_text(head + "## Models and agents used" + section + "\n## " + tail)


if __name__ == "__main__":
    main()

"""Check docs/BRIEF.txt and docs/STACK.txt (plan 8.4): each at most 1,024 characters, and every
number in them is listed in docs/numbers.json with the evidence file and JSON field it is read
from (`file#field.path`, or `file#len(field)` for a count), whose value must equal it
(PROMPT.md 8, rule 3: no number without evidence).

Not numbers here: gate, level and requirement names (G1, L4, R2), model IDs (claude-...-5-5),
hex commit hashes. Usage: python scripts/check_docs.py [repo root]; exit 1 with one line per
problem.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

LIMIT = 1024
DOCS = ("BRIEF.txt", "STACK.txt")
_IDENTIFIER = re.compile(r"\b[GLR]\d+\b|\bclaude-[a-z0-9-]+|\b[0-9a-f]{7,40}\b")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)*%?(?![\w])")


def numbers(text: str) -> set[str]:
    return set(_NUMBER.findall(_IDENTIFIER.sub(" ", text)))


def lookup(root: Path, ref: str):
    """`file#a.b` reads field a.b; `file#len(a.b)` counts its items."""
    path, _, field = ref.partition("#")
    count = field.startswith("len(") and field.endswith(")")
    value = json.loads((root / path).read_text())
    for key in (field[4:-1] if count else field).split("."):
        value = value[key]
    return len(value) if count else value


def problems(root: Path) -> list[str]:
    sources = json.loads((root / "docs" / "numbers.json").read_text())
    found = []
    for name in DOCS:
        text = (root / "docs" / name).read_text()
        if len(text) > LIMIT:
            found.append(f"{name}: {len(text)} characters (at most {LIMIT})")
        mapped = sources.get(name, {})
        for number in sorted(numbers(text)):
            if number not in mapped:
                found.append(f"{name}: {number} has no evidence in docs/numbers.json")
                continue
            try:
                value = lookup(root, mapped[number])
            except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
                found.append(f"{name}: {number}: {mapped[number]} unreadable ({exc!r})")
                continue
            if str(value) != number and not (
                isinstance(value, int | float) and float(value) == float(number.rstrip("%"))
            ):
                found.append(f"{name}: {number} but {mapped[number]} is {str(value)[:80]}")
        for number in sorted(set(mapped) - numbers(text)):
            found.append(f"{name}: docs/numbers.json lists {number}, which the text does not use")
    return found


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent
    found = problems(root)
    for p in found:
        print(p)
    print(f"check_docs: {'FAIL' if found else 'OK'} ({', '.join(DOCS)})")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

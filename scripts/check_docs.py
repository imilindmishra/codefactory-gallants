"""Check the docs against the evidence (plan 8.4, 8.10; PROMPT.md 8, rule 3: no number without
evidence).

Checked: README.md, TECHNICAL.md, docs/BRIEF.txt, docs/STACK.txt, docs/DEMO_SCRIPT.md and
docs/DECK_OUTLINE.md. BRIEF and STACK must also be at most 1,024 characters.

Every number in a doc (digits with any sign, `$`, `%`, unit or ordinal attached, and cardinal
number words) must sit inside a phrase listed for that doc in docs/numbers.json. The phrase's
numbers are matched in order to its sources, and each must equal what its source holds:

  reports/x.json#a.b       a field of an evidence file (`#len(a.b)` counts items; .jsonl rows
                           are indexed: `#0.cost_usd`)
  code:<path>:<NAME>       a module-level constant in the factory's code (`len(NAME)` counts)
  config:<path>:<a.b>      a key in a TOML file (factory.toml, pyproject.toml)
  spec:PROMPT.md           the number appears in the binding spec itself (rules, formula)

Numeric values compare after rounding to the decimals shown (`$0.09` matches 0.0944) and `%` reads a
fraction (90% matches 0.9); a string value must contain the number. Keying by phrase means
swapping two numbers changes the phrase, so it fails.

Not numbers, and checked as what they are: gate and level names (G1-G12 and L0-L6 only), model IDs
(each must be a model in factory.toml), hex hashes (they contain a letter a-f), dates, clock times,
SHA-256, pass@k, references (PROMPT.md 3, plan 2.7, section 4), ordered-list and heading numbers.
Code spans and fenced code blocks quote names, commands and output verbatim and are not read.
A section's table rows may be exempted only with the name of the test that checks them instead.

Usage: python scripts/check_docs.py [repo root]; exit 1 with one line per problem.
"""

from __future__ import annotations

import ast
import json
import re
import sys
import tomllib
from pathlib import Path

LIMIT = 1024
LIMITED = ("docs/BRIEF.txt", "docs/STACK.txt")
DOCS = ("README.md", "TECHNICAL.md", *LIMITED, "docs/DEMO_SCRIPT.md", "docs/DECK_OUTLINE.md")
_CARDINALS = (
    "zero _ two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty"
).split()
WORDS = {w: n for n, w in enumerate(_CARDINALS) if w != "_"} | {
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90, "hundred": 100, "thousand": 1000, "million": 10**6,
}  # fmt: skip
_MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
_SKIP = re.compile(
    r"`[^`]*`"  # code span
    r"|\bSHA-256\b|\bpass@[\dk]+"
    r"|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2} (?:" + _MONTHS + r")[a-z]* \d{4}\b"
    r"|\b\d{1,2}:\d{2}\b"  # clock times
    r"|\b(?:PROMPT\.md|plan|item|section|review|milestone|step)\s+\d+(?:\.\d+)*[a-z]?\b"
    r"|\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,64}\b"  # hex hash: needs a letter a-f
    r"|^\s*#*\s*\d+\.(?=\s)",  # ordered-list or heading number
    re.M,
)
_GATE = re.compile(r"\b([GL])(\d+)\b")
# A model ID ends in a version number (claude-sonnet-5-5); claude-code is an agent, not a model.
_MODEL = re.compile(r"\b(?:claude|gpt|gemini|llama|mistral)(?:-[a-z]+)*(?:-\d+)+\b")
_NUMBER = re.compile(
    r"(?<![\w.])[-−]?\$?\d+(?:[.,]\d+)*%?[A-Za-z]*" r"|\b(?:" + "|".join(WORDS) + r")\b",
    re.I,
)


def _blank(match: re.Match) -> str:
    return re.sub(r"\S", " ", match[0])


def readable(text: str, exempt: list[str]) -> str:
    """The doc with fences, exempt sections and skipped spans blanked (positions kept)."""
    text = re.sub(r"^```.*?^```", _blank, text, flags=re.S | re.M)
    for heading in exempt:
        start = text.find(heading)
        if start >= 0:
            nxt = text.find("\n## ", start + len(heading))
            end = len(text) if nxt < 0 else nxt
            # Only the section's table rows: its prose is still read.
            rows = re.sub(r"^\|.*$", _blank, text[start:end], flags=re.M)
            text = text[:start] + rows + text[end:]
    return _SKIP.sub(_blank, text)


def tokens(text: str) -> list[re.Match]:
    return list(_NUMBER.finditer(text))


def names_problems(text: str, models: set) -> list[str]:
    """Gate and level names outside the factory's range; model IDs not in factory.toml."""
    found = []
    for kind, n in _GATE.findall(text):
        low, high = (1, 12) if kind == "G" else (0, 6)
        if not low <= int(n) <= high:
            found.append(f"{kind}{n} is not a gate or level the factory has")
    for model in _MODEL.findall(text):
        if model not in models:
            found.append(f"model {model} is not configured in factory.toml")
    return found


def lookup(root: Path, ref: str):
    if ref.startswith("spec:"):
        return (root / ref[5:]).read_text()
    if ref.startswith("code:"):
        _, path, name = ref.split(":", 2)
        count = name.startswith("len(") and name.endswith(")")
        name = name[4:-1] if count else name
        for node in ast.parse((root / path).read_text()).body:
            targets = getattr(node, "targets", None) or [getattr(node, "target", None)]
            if isinstance(targets[0], ast.Name) and targets[0].id == name and node.value:
                value = ast.literal_eval(node.value)
                return len(value) if count else value
        raise KeyError(name)
    if ref.startswith("config:"):
        _, path, field = ref.split(":", 2)
        value = tomllib.loads((root / path).read_text())
        for key in field.split("."):
            value = value[key]
        return value
    path, _, field = ref.partition("#")
    count = field.startswith("len(") and field.endswith(")")
    raw = (root / path).read_text()
    if path.endswith(".jsonl"):
        value = [json.loads(x) for x in raw.splitlines() if x.strip()]
    else:
        value = json.loads(raw)
    for key in (field[4:-1] if count else field).split("."):
        value = value[int(key)] if isinstance(value, list) else value[key]
    return len(value) if count else value


def _numeric(token: str):
    t = token.lower().replace("−", "-").replace(",", "").lstrip("$")
    if t in WORDS:
        return float(WORDS[t]), 0, False
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)(%?)", t)
    if not m:
        return None, 0, False
    decimals = len(m[1].split(".")[1]) if "." in m[1] else 0
    return float(m[1]), decimals, bool(m[2])


def matches(token: str, value) -> bool:
    """The token equals the value: numerically (rounded to the token's decimals; % reads a
    fraction), or as text the string value contains as a whole word."""
    number, decimals, percent = _numeric(token)
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        if number is None:
            return False
        v = value * 100 if percent and value <= 1 else value
        return round(v, decimals) == number
    if isinstance(value, str):
        bare = token.lstrip("$")
        return re.search(rf"(?<![\w.]){re.escape(bare)}(?![\w])", value, re.I) is not None
    return False


def _flat(text: str) -> tuple[str, list[int]]:
    """Whitespace collapsed, with each output character's position in the original."""
    out: list[str] = []
    where: list[int] = []
    for i, ch in enumerate(text):
        if ch.isspace():
            if out and out[-1] == " ":
                continue
            ch = " "
        out.append(ch)
        where.append(i)
    return "".join(out), where


def _models(root: Path) -> set:
    config = tomllib.loads((root / "factory.toml").read_text())
    roles = config.get("roles", {}).values()
    found = {r.get(k) for r in roles for k in ("model", "fallback_model")}
    return (found | {config.get("g12", {}).get("model")}) - {None, ""}


def problems(root: Path) -> list[str]:
    spec = json.loads((root / "docs" / "numbers.json").read_text())
    models = _models(root)
    tests_text = "\n".join(p.read_text() for p in (root / "tests").glob("test_*.py"))
    found = []
    for doc in DOCS:
        path = root / doc
        if not path.is_file():
            found.append(f"{doc}: missing")
            continue
        text = path.read_text()
        entry = spec.get(doc, {})
        if doc in LIMITED and len(text) > LIMIT:
            found.append(f"{doc}: {len(text)} characters (at most {LIMIT})")
        for heading, test in entry.get("exempt", {}).items():
            if f"def {test.split('::')[-1]}(" not in tests_text:
                found.append(f"{doc}: exempt section {heading!r} names no existing test {test}")
        visible = readable(text, list(entry.get("exempt", {})))
        found += [f"{doc}: {p}" for p in names_problems(visible, models)]
        visible = _MODEL.sub(_blank, visible)  # checked above; its digits are not numbers
        flat, where = _flat(visible)
        flat_tokens = tokens(flat)
        covered: set[int] = set()
        for item in entry.get("phrases", []):
            phrase = " ".join(_SKIP.sub(_blank, item["phrase"]).split())  # as the text is read
            hits = [m.start() for m in re.finditer(re.escape(phrase), flat)]
            if not hits:
                found.append(f"{doc}: numbers.json phrase not in the text: {phrase!r}")
                continue
            for start in hits:
                inner = [t for t in flat_tokens if start <= t.start() < start + len(phrase)]
                if len(inner) != len(item["sources"]):
                    found.append(
                        f"{doc}: {phrase!r} has {len(inner)} numbers, "
                        f"{len(item['sources'])} sources"
                    )
                    continue
                for tok, ref in zip(inner, item["sources"], strict=True):
                    covered.add(where[tok.start()])
                    try:
                        value = lookup(root, ref)
                    except (OSError, KeyError, IndexError, ValueError, SyntaxError) as exc:
                        found.append(f"{doc}: {tok[0]}: {ref} unreadable ({exc!r})")
                        continue
                    if not matches(tok[0], value):
                        found.append(f"{doc}: {tok[0]} but {ref} is {str(value)[:80]}")
        for tok in tokens(visible):
            if tok.start() not in covered:
                line = visible.count("\n", 0, tok.start()) + 1
                found.append(f"{doc}:{line}: {tok[0]} has no evidence in docs/numbers.json")
    return found


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent
    found = problems(root)
    for p in found:
        print(p)
    print(f"check_docs: {'FAIL' if found else 'OK'} ({len(DOCS)} docs)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

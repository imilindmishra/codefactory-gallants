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
  spec:PROMPT.md:<phrase>  the binding spec states it: the phrase, number included, is in
                           PROMPT.md

Numeric values compare after rounding to the decimals shown, within 5% (`$0.09` matches 0.0944,
`$0.` and `$2` do not match 0.0944 and 2.47); `%` reads a fraction (90% matches 0.9); a string
value must contain the number, and hand-written text (manual-fix descriptions) is never evidence.
Keying by phrase means swapping two numbers changes the phrase, so it fails.

Names are checked, not skipped: gate and level names must be G1-G12 or L0-L6; anything shaped like
a model ID must be configured in factory.toml; a hex hash must be a git commit or appear in an
evidence file; `plan X.Y` must be a plan item and `PROMPT.md N` a section of the spec. Dates,
SHA-256, pass@k and requirement ids (R1) are not numbers. A list or heading number is a marker only
at the start of a line and in sequence. Code spans and fences are read too: there a digit glued to
an identifier (G7.json, python3) is part of a name. A section's table rows may be exempted only by
naming `tests/<file>::<function>`, the test that checks every row instead.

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
HAND_WRITTEN = ("reports/manual_fixes.jsonl",)
MAX_ROUNDING = 0.05  # a rounded number may differ from its source by at most 5%
LIMITED = ("docs/BRIEF.txt", "docs/STACK.txt")
DOCS = ("README.md", "TECHNICAL.md", *LIMITED, "docs/DEMO_SCRIPT.md", "docs/DECK_OUTLINE.md")
_CARDINALS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty"
).split()
WORDS = {w: n for n, w in enumerate(_CARDINALS)} | {
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90, "hundred": 100, "thousand": 1000, "million": 10**6, "dozen": 12,
    "once": 1, "twice": 2, "thrice": 3, "half": 0.5,
}  # fmt: skip
_MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
# Not numbers: blanked, never checked against evidence (they make no claim about it).
_NAMES = re.compile(
    r"\bSHA-256\b|\bpass@[\dk]+\b|\bR\d+\b"
    r"|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2} (?:" + _MONTHS + r")[a-z]* \d{4}\b"
)
# Checked, then blanked: references, hashes, gate and level names, model IDs.
_REF = re.compile(r"\b(PROMPT\.md|plan|section)\s+(\d+(?:\.\d+)*[a-z]?)\b")
_HASH = re.compile(r"\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,64}\b")
_GATE = re.compile(r"\b([GL])(\d+)\b")
# Anything shaped like a model ID (vendor-name-version, o3, deepseek-v4) must be configured.
_MODEL = re.compile(r"\b(?:[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)*-v?\d+(?:[.-]\d+)*|o\d(?:-[a-z]+)?)\b")
_MARKER = re.compile(r"^(#+\s*)?(\d+)\.(?=\s)", re.M)
_SPAN = re.compile(r"^```.*?^```|`[^`\n]*`", re.S | re.M)
# In prose a number may have letters glued on (x10, 5min, 1st, L7s): still a number.
_NUMBER = re.compile(
    r"(?<![\w.])(?:[A-Za-z]+(?=\d))?[-−]?\$?\.?\d+(?:[.,]\d+)*%?[A-Za-z]*"
    r"|\b(?:" + "|".join(WORDS) + r")\b",
    re.I,
)
# Inside code, a digit glued to an identifier (G7.json, g12, python3) is part of a name.
_CODE_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)*%?(?![\w])")


def _blank(match: re.Match) -> str:
    return re.sub(r"\S", " ", match[0])


def _blank_span(text: str, start: int, end: int) -> str:
    return text[:start] + re.sub(r"\S", " ", text[start:end]) + text[end:]


class Context:
    """What a doc's names are checked against: the plan, the spec, git, the evidence, config."""

    def __init__(self, root: Path):
        import subprocess

        self.root = root
        plan = (root / "IMPLEMENTATION_PLAN.md").read_text()
        self.plan_items = set(re.findall(r"^- \[[ x]\] (\d+\.\d+[a-z]?)\b", plan, re.M))
        prompt = (root / "PROMPT.md").read_text()
        self.sections = set(re.findall(r"^## (\d+)\.", prompt, re.M))
        self.evidence = "\n".join(p.read_text() for p in sorted((root / "reports").glob("*.json")))
        self.models = _models(root)
        self._git = lambda h: (
            subprocess.run(
                ["git", "-C", str(root), "cat-file", "-e", f"{h}^{{commit}}"], capture_output=True
            ).returncode
            == 0
        )

    def ref_ok(self, kind: str, number: str) -> bool:
        if kind == "plan":
            return number in self.plan_items
        return number.split(".")[0] in self.sections

    def hash_ok(self, h: str) -> bool:
        return h in self.evidence or self._git(h)


def readable(text: str, exempt: list[str], ctx: Context) -> tuple[str, list[str]]:
    """The doc with every non-number blanked (positions kept), and problems with its names.
    Table rows of an exempt section are blanked; nothing else is skipped unchecked."""
    found = []
    for heading in exempt:
        start = text.find(heading)
        if start >= 0:
            nxt = text.find("\n## ", start + len(heading))
            end = len(text) if nxt < 0 else nxt
            rows = re.sub(r"^\|.*$", _blank, text[start:end], flags=re.M)
            text = text[:start] + rows + text[end:]
    text = _NAMES.sub(_blank, text)
    for m in list(_REF.finditer(text)):
        if not ctx.ref_ok(m[1], m[2]):
            found.append(f"{m[0]} does not exist")
        text = _blank_span(text, m.start(), m.end())
    for m in list(_HASH.finditer(text)):
        if not ctx.hash_ok(m[0]):
            found.append(f"{m[0]} is neither a commit in git nor in an evidence file")
        text = _blank_span(text, m.start(), m.end())
    for m in list(_GATE.finditer(text)):
        low, high = (1, 12) if m[1] == "G" else (0, 6)
        if not low <= int(m[2]) <= high:
            found.append(f"{m[0]} is not a gate or level the factory has")
        text = _blank_span(text, m.start(), m.end())
    for m in list(_MODEL.finditer(text)):
        if m[0] not in ctx.models:
            found.append(f"model {m[0]} is not configured in factory.toml")
        text = _blank_span(text, m.start(), m.end())
    # Code spans and fences: keep the numbers, blank digits that are part of a name.
    for m in list(_SPAN.finditer(text)):
        keep = [(t.start() + m.start(), t.end() + m.start()) for t in _CODE_NUMBER.finditer(m[0])]
        chars = list(text)
        for k in range(m.start(), m.end()):
            if text[k].isdigit() and not any(a <= k < b for a, b in keep):
                chars[k] = " "
        text = "".join(chars)
    # A list or heading number counts as a marker only at the start of a line, in sequence.
    last: dict[bool, int] = {}
    for m in list(_MARKER.finditer(text)):
        heading, n = bool(m[1]), int(m[2])
        if n == 1 or n == last.get(heading, 0) + 1:
            last[heading] = n
            text = _blank_span(text, m.start(), m.end())
    return text, found


def tokens(text: str) -> list[re.Match]:
    return list(_NUMBER.finditer(text))


def lookup(root: Path, ref: str):
    if ref.startswith("spec:"):
        # spec:PROMPT.md:<phrase>: the phrase, number included, must be in the spec as written.
        path, _, phrase = ref[5:].partition(":")
        if not phrase:
            raise ValueError("a spec source names the phrase it quotes: spec:PROMPT.md:<phrase>")
        if " ".join(phrase.split()) not in " ".join((root / path).read_text().split()):
            raise KeyError(f"phrase not in {path}: {phrase!r}")
        return phrase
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
    inner = field[4:-1] if count else field
    for key in inner.split(".") if inner else []:
        value = value[int(key)] if isinstance(value, list) else value[key]
    if path in HAND_WRITTEN and isinstance(value, str):
        # A person wrote this text; only its numbers (cost_usd) are recorded values.
        raise ValueError(f"{path} text is hand-written, not evidence a command produced")
    return len(value) if count else value


def _numeric(token: str):
    t = token.lower().replace("−", "-").replace(",", "").lstrip("$")
    if t in WORDS:
        return float(WORDS[t]), 1 if WORDS[t] == 0.5 else 0, False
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
        # Rounding to the decimals shown, but never so coarse that it hides the value
        # ("$0." is not 0.0944; "$2" is not 2.47).
        close = v == number or (v != 0 and abs(number - v) / abs(v) <= MAX_ROUNDING)
        return round(v, decimals) == number and close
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
    ctx = Context(root)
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
            file, _, func = test.partition("::")
            test_file = root / file
            if not (file.startswith("tests/") and test_file.is_file() and func
                    and f"def {func}(" in test_file.read_text()):  # fmt: skip
                found.append(f"{doc}: exempt section {heading!r} names no existing test {test}")
        visible, named = readable(text, list(entry.get("exempt", {})), ctx)
        found += [f"{doc}: {p}" for p in named]
        flat, where = _flat(visible)
        flat_tokens = tokens(flat)
        covered: set[int] = set()
        for item in entry.get("phrases", []):
            phrase = " ".join(readable(item["phrase"], [], ctx)[0].split())  # as the text is read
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

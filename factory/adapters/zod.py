"""colinhacks/zod: how the repository installs and tests itself (plan 9.1, second ecosystem).

Selected by targets/zod/factory.toml ([repo] adapter = "zod"); run the factory from that
directory. Everything specific to zod lives here or in that config (hard rule 5).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import PurePosixPath

from factory import environment

# The grader (reward.py, patch_guard.py) is Python, standard library only. Debian's python3 runs
# it; nothing in zod's test run uses it. DECISION: an addition the repo does not declare, needed
# by the factory's verifier, not by zod's tests.
SYSTEM_PACKAGES = ("python3",)
PYTHON = "python3"

# The base image (node:24-slim, digest in the config) matches .nvmrc (24) at the base commit.
COPY_FROM = ()

# Read from the repository at the base commit, not assumed: package.json pins
# "packageManager": "pnpm@10.12.1" (corepack fetches exactly that) and pnpm-lock.yaml is the
# lockfile; the CI workflow (test.yml) runs `pnpm install` then `pnpm test` (= `vitest run`).
# DEPARTURES, on purpose: --frozen-lockfile (CI's install would also refuse a lockfile change);
# --ignore-scripts, because the root `prepare` (husky) and the docs package's postinstall write
# ignored files (.husky/_, packages/docs/.source) that the agent's collect step (`git add -A -f`)
# would sweep into every patch. No test needs them (pnpm 10 skips dependency build scripts by
# default anyway). CI's `pnpm build` is skipped: the tests import source through the
# `@zod/source` condition in vitest.config.ts, never the build output.
INSTALL = (
    "corepack enable && COREPACK_ENABLE_DOWNLOAD_PROMPT=0"
    " pnpm install --frozen-lockfile --ignore-scripts",
)

# Shuffling is built into vitest; the validation image adds only G4's Node preload
# (gates/g4_effects.cjs), which records the variant's effects and passes on the order flags.
VALIDATION_INSTALL = ()
G4_EFFECTS = "node"

# G4's knobs for Node (plan 9.3), observed from inside the run by g4_effects.cjs. DECISION:
# LANG varies the Intl locale (Node reads only the language from it, never the encoding: the
# Python variants' en_US.ISO-8859-1/-15 both mean en-US); TZ uses zone names (ICU ignores POSIX
# strings such as IST-5:30, which read as UTC); PYTHONHASHSEED has no Node counterpart (object,
# Map and Set iterate in insertion order by spec; Math.random is already unseeded per process).
G4_VARIANT_ENV = (
    {"COLUMNS": "80", "LANG": "C.UTF-8", "TZ": "UTC"},
    {"COLUMNS": "40", "LANG": "de_DE.UTF-8", "TZ": "Asia/Kolkata"},
    {"COLUMNS": "200", "LANG": "ja_JP.UTF-8", "TZ": "America/New_York"},
)

# The repo's own test command (`pnpm test` = `vitest run`) narrowed to the zod package's
# project. DEPARTURE: --configLoader runner. Tests run as an unprivileged user on a checkout it
# cannot write, and vite's default config loader writes a bundled copy of vitest.config.ts next
# to it (EACCES); the runner loader evaluates the same file without writing.
TEST_CMD = ("vitest", "run", "--configLoader", "runner", "--project", "zod")
VERIFIER_CMD = TEST_CMD
# ponytail: no os._exit wrapper as for pytest. Tests run in vitest's worker processes, the JUnit
# report is written by the main process, and test.sh kills every leftover process before it
# reads it; code under test that outlives that window is the same ceiling as TECHNICAL.md's.

SOURCE_DIR = "packages/zod/src/v4/classic"
PACKAGE = "zod"
DOC_PATHS = ("packages/docs/content", "README.md")

# The graded suite: zod 4's classic API tests (89 files). The verifier restores this directory
# from the pristine tarball, plus the files vitest loads to run it (PRISTINE_EXTRA): the root and
# package configs, the setup file they name and the tsconfigs the type check reads.
TESTS_DIR = "packages/zod/src/v4/classic/tests"
TEST_CONFIG = "vitest.config.ts"
PRISTINE_EXTRA = (
    "vitest.config.ts",
    "vitest.compile.config.ts",
    "packages/zod/vitest.config.ts",
    "scripts/fail-on-console.ts",
    "tsconfig.json",
    "packages/zod/tsconfig.json",
    "packages/zod/tsconfig.test.json",
)
FEATURE_SUFFIX = ".test.ts"

# Generation-stage test-writing rules (unused until a zod generation run).
BANNED_TEST_CALLS = ()
WRAPPING_CALLS = ()
WIDTH_SETTINGS = ()

PROMPT_VARIANT = "vitest"
SOURCE_SUFFIX = ".ts"
CODE_FENCE = "ts"
SOURCE_LIMIT = 160_000
SOLVE_TARGETS = (TESTS_DIR,)
DOC_SUFFIXES = (".md", ".mdx")
TEXT_SUFFIXES = (".ts", ".md", ".mdx")
SEMANTIC_MUTANTS = False
INDEPENDENT_SOLVER = False

# DECISION: shuffle file order only. zod's suite orders tests inside a file on purpose
# (instance-footprint.test.ts "a subclass's own members survive the install" relies on earlier
# tests having built ZodNumber's prototype, and says so); with --sequence.shuffle it failed under
# the random and seed-3 orders in the first probe, every time. zod never shuffles tests itself.
RANDOM_ORDER_ARGS = ("--sequence.shuffle.files", "--sequence.seed={seed}")

VENV_BIN = "node_modules/.bin"
# pnpm puts a node_modules in the root and in workspace packages; none is the agent's work.
PROTECTED = ("node_modules", "*/node_modules/*")

# CI=true: vitest never writes snapshots and fails on a missing one instead.
ENV = {"CI": "true", "COREPACK_ENABLE_NETWORK": "0"}

# Last build step: the zod the tests import is the checkout, vitest is the locked one, and the
# install left nothing else outside git (the collect step would carry it into every patch).
BUILD_CHECK = (
    'test "$(readlink -f node_modules/zod)" = /app/packages/zod'
    ' && test -z "$(git status --porcelain --ignored | grep -v node_modules/)"'
    " && vitest --version && python3 --version"
)


def run_args(
    junit: str, targets: Sequence[str] = (), config: str | None = None, rootdir: str | None = None
) -> list[str]:
    """vitest reads its config in place (it resolves files relative to itself), so config and
    rootdir are unused: the verifier restores the config files from the pristine tarball."""
    return ["--reporter=junit", f"--outputFile={junit}", *targets]


def collect_cmd(
    targets: Sequence[str] = (), config: str | None = None, rootdir: str | None = None
) -> list[str]:
    """`vitest list` as JSON. It writes JSON reliably only to a file, so the command prints it."""
    listing = [*TEST_CMD[2:], "--json=/tmp/factory_collect.json", *targets]
    return [
        "bash",
        "-c",
        'rm -f /tmp/factory_collect.json; vitest list "$@" > /dev/null 2>&1;'
        " cat /tmp/factory_collect.json",
        "collect",
        *listing,
    ]


def parse_collected(stdout: str, workdir: str) -> list[str]:
    """IDs in the JUnit form: `<path from workdir>::<suite > test>`. vitest lists each test twice
    (the run and its type check); the IDs are a set. Lines before the JSON (G1 prints the patch
    check's exit code first) are skipped."""
    start = 0 if stdout.startswith("[") else stdout.find("\n[") + 1
    try:
        items = json.loads(stdout[start:])
    except json.JSONDecodeError:
        return []
    ids = {
        f"{PurePosixPath(i['file']).relative_to(workdir)}::{i['name']}"
        for i in items
        if str(i.get("file", "")).startswith(workdir.rstrip("/") + "/")
    }
    return sorted(ids)


def select_args(nodeid: str) -> list[str]:
    """Run one test: its file, and -t matching its full name. vitest joins suite and test names
    with a space for -t (" > " in JUnit); the type check prefixes the file path."""
    path, _, name = nodeid.partition("::")
    literal = re.sub(r"[.*+?^${}()|[\]\\]", r"\\\g<0>", name.replace(" > ", " "))  # JS-safe
    return [path, "-t", r"^(\S+\.test\.ts )?" + literal + "$"]


def order_env(seed: int) -> dict[str, str]:
    """G4's random order reaches the unchanged test.sh through the validation image's preload."""
    order = " ".join(a.format(seed=seed) for a in RANDOM_ORDER_ARGS)
    return {"FACTORY_G4_ARGS": order, "NODE_OPTIONS": f"--require={environment.NODE_EFFECTS_PATH}"}


_REGEX_AFTER = frozenset("(,=:[!&|?{};+-*%<>^")
_REGEX_WORDS = frozenset(
    "await case delete do else in instanceof new of return throw typeof void yield".split()
)
_DECL = re.compile(
    r"(?P<export>export\s+(?:default\s+)?)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
    r"(?P<kind>function\*?|class|interface|type|enum|const|let|var|namespace)\s+"
    r"(?P<name>[A-Za-z_$][\w$]*)"
)
_CONTINUED = frozenset(")]}>|&.?:=,~`")
_MEMBER = re.compile(
    r"(?P<mods>(?:(?:public|private|protected|static|readonly|abstract|override|declare|async"
    r"|accessor|get|set)\s+)*)(?P<name>[A-Za-z_$][\w$]*)\s*\??\s*(?P<rest>[<(:=;])"
)


def _literal_end(text: str, i: int) -> int:
    quote, j, n = text[i], i + 1, len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
        elif c == quote:
            return j + 1
        elif c == "\n" and quote != "`":
            return j
        elif quote == "`" and text.startswith("${", j):
            j = _expression_end(text, j + 2)
        else:
            j += 1
    return n


def _expression_end(text: str, j: int) -> int:
    depth, n = 1, len(text)
    while j < n:
        c = text[j]
        if c in "\"'`":
            j = _literal_end(text, j)
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return n


def _regex_end(text: str, i: int) -> int:
    j, n, in_class = i + 1, len(text), False
    while j < n and text[j] != "\n":
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            j += 1
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            return j
        j += 1
    return -1


def _regex_allowed(chars: list[str], i: int) -> bool:
    k = i - 1
    while k >= 0 and chars[k].isspace():
        k -= 1
    if k < 0 or chars[k] in _REGEX_AFTER:
        return True
    start = k
    while start >= 0 and (chars[start].isalnum() or chars[start] in "_$"):
        start -= 1
    return "".join(chars[start + 1 : k + 1]) in _REGEX_WORDS


def _mask(source: str) -> str:
    chars, i, n = list(source), 0, len(source)

    def fill(start: int, end: int, char: str) -> None:
        for k in range(start, end):
            if chars[k] != "\n":
                chars[k] = char

    while i < n:
        c = source[i]
        if source.startswith("//", i):
            end = source.find("\n", i)
            end = n if end < 0 else end
            fill(i, end, " ")
        elif source.startswith("/*", i):
            end = source.find("*/", i + 2)
            end = n if end < 0 else end + 2
            fill(i, end, " ")
        elif c in "\"'`":
            end = _literal_end(source, i)
            fill(i + 1, end - 1 if end - 1 > i and source[end - 1] == c else end, "~")
        elif c == "/" and _regex_allowed(chars, i) and (end := _regex_end(source, i)) > 0:
            fill(i + 1, end, "~")
        else:
            end = i + 1
        i = end
    return "".join(chars)


def _depths(masked: str) -> list[int]:
    depths, depth = [0], 0
    for c in masked:
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(depth - 1, 0)
        elif c == "\n":
            depths.append(depth)
    return depths


def _until(masked: str, i: int, stops: str, limit: int) -> int:
    depth = 0
    for j in range(i, limit):
        c = masked[j]
        if depth == 0 and c in stops and masked[j : j + 2] not in ("=>", "=="):
            return j
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth < 0:
                return j
    return limit


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _split_top(text: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for c in text:
        depth += (c in "<([{") - (c in ">)]}")
        if c == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += c
    return [p for p in [*parts, current.strip()] if p]


def _bases(header: str) -> list[str]:
    header = header.strip()
    if header.startswith("<"):
        depth = 0
        for j, c in enumerate(header):
            depth += (c == "<") - (c == ">" and header[j - 1] != "=")
            if depth == 0:
                header = header[j + 1 :].strip()
                break
    match = re.match(r"(?:extends\s+(.*?))?\s*(?:implements\s+(.*))?$", header, re.S)
    return _split_top(match[1] or "") + _split_top(match[2] or "") if match else []


def _jsdoc(raw: list[str], start: int) -> tuple[int, str]:
    k = start - 1
    if k < 0 or not raw[k].strip().endswith("*/"):
        return start, ""
    while k > 0 and "/*" not in raw[k]:
        k -= 1
    if "/**" not in raw[k]:
        return start, ""
    text = [re.sub(r"^\s*(?:/\*\*|\*(?!/))?", "", line) for line in raw[k:start]]
    first = next((t.removesuffix("*/").strip() for t in text if t.removesuffix("*/").strip()), "")
    return k, first[:160]


def declarations(source: str) -> list[dict]:
    masked = _mask(source)
    clean = "".join(" " if m == " " else c for c, m in zip(source, masked, strict=True))
    lines, raw = masked.split("\n"), source.split("\n")
    depths = _depths(masked)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line) + 1)

    def signature(start: int, stops: str, limit: int) -> str:
        return _collapse(clean[start : _until(masked, start, stops, limit)])

    starts = [
        k
        for k, line in enumerate(lines)
        if depths[k] == 0 and line[:1].strip() and line[0] not in _CONTINUED
    ]
    found = []
    for idx, k in enumerate(starts):
        match = _DECL.match(lines[k])
        if not match:
            continue
        stop = starts[idx + 1] if idx + 1 < len(starts) else len(lines)
        end = max(j for j in range(k, stop) if lines[j].strip())
        kind, name = match["kind"].rstrip("*"), match["name"]
        limit, after = offsets[end + 1] - 1, offsets[k] + match.end()
        doc_start, doc = _jsdoc(raw, k)
        record = {"name": name, "kind": kind, "exported": bool(match["export"]), "private": False}
        record |= {"start": k + 1, "end": end + 1, "doc_start": doc_start + 1, "doc": doc}
        if kind in ("interface", "class"):
            record["bases"] = _bases(clean[after : _until(masked, after, "{", limit)])
        elif kind == "function":
            record["signature"] = signature(after, "{;", limit)
        elif kind == "type":
            record["signature"] = signature(after, ";", limit)[:160]
        elif kind in ("const", "let", "var") and masked[after:limit].lstrip().startswith(":"):
            record["signature"] = signature(after, "=;", limit)
        found.append(record)
        if kind not in ("interface", "class"):
            continue
        body = [j for j in range(k + 1, end) if depths[j] == 1 and lines[j].strip()]
        indent = min((len(lines[j]) - len(lines[j].lstrip()) for j in body), default=0)
        heads = [
            j
            for j in body
            if len(lines[j]) - len(lines[j].lstrip()) == indent
            and lines[j][indent] not in _CONTINUED
        ]
        for h, j in enumerate(heads):
            member = _MEMBER.match(lines[j], indent)
            if not member:
                continue
            following = heads[h + 1] if h + 1 < len(heads) else end
            last = max(i for i in range(j, following) if lines[i].strip())
            method = member["rest"] in "<("
            doc_start, doc = _jsdoc(raw, j)
            found.append(
                {
                    "name": f"{name}.{member['name']}",
                    "kind": "method" if method else "property",
                    "exported": record["exported"],
                    "private": member["name"].startswith("_")
                    or bool(re.search(r"\b(?:private|protected)\b", member["mods"])),
                    "start": j + 1,
                    "end": last + 1,
                    "doc_start": doc_start + 1,
                    "doc": doc,
                    "signature": signature(
                        offsets[j] + member.end("name"),
                        "{;" if method and kind == "class" else ";",
                        offsets[last + 1] - 1,
                    ),
                }
            )
    return found


def _modules(paths, source_dir: str) -> list[str]:
    prefix, tests = source_dir.rstrip("/") + "/", TESTS_DIR.rstrip("/") + "/"
    return [
        p
        for p in paths
        if p.startswith(prefix) and p.endswith(SOURCE_SUFFIX) and not p.startswith(tests)
    ]


def module_files(paths) -> list[str]:
    return _modules(paths, SOURCE_DIR)


def symbols(files: dict[str, bytes], source_dir: str, package: str) -> list[dict]:
    found = []
    prefix = source_dir.rstrip("/") + "/"
    for path in _modules(sorted(files), source_dir):
        parts = [p for p in path[len(prefix) : -len(SOURCE_SUFFIX)].split("/") if p != "index"]
        module = ".".join([package, *parts])
        seen = set()
        for d in declarations(files[path].decode("utf-8", "replace")):
            name = f"{module}.{d['name']}"
            if not d["exported"] or d["private"] or name in seen:
                continue
            seen.add(name)
            detail = (
                {"bases": d["bases"]} if "bases" in d else {"signature": d.get("signature", "")}
            )
            found.append({"name": name, "kind": d["kind"], **detail, "doc": d["doc"]})
    return found


def symbol_source(files: dict[str, str], name: str, source_dir: str, package: str) -> str:
    parts = name.split(".")
    if parts[0] != package:
        return ""
    for split in range(len(parts) - 1, 0, -1):
        module, inner = parts[1:split], ".".join(parts[split:])
        for candidate in ("/".join(module), "/".join([*module, "index"])):
            path = f"{source_dir.rstrip('/')}/{candidate}{SOURCE_SUFFIX}"
            if path not in files:
                continue
            text = files[path]
            found = [d for d in declarations(text) if d["name"] == inner]
            if found:
                lines = text.split("\n")
                return "\n\n".join("\n".join(lines[d["doc_start"] - 1 : d["end"]]) for d in found)
    return ""


def owners(source: str, lines: set[int]) -> set[str]:
    spans = declarations(source)
    masked = _mask(source).split("\n")
    found = set()
    for line in lines:
        if line > len(masked) or not masked[line - 1].strip():
            continue
        inside = [d for d in spans if d["start"] <= line <= d["end"]]
        found.add(
            max(inside, key=lambda d: (d["start"], -d["end"]))["name"] if inside else "<module>"
        )
    return found


_SPAN = re.compile(r"`([^`]+)`")
_CALLED = re.compile(r"(?<![\w$])([A-Za-z_$][\w$]*)\s*(?:<[^<>()]*>)?\s*\(")
_CAMEL = re.compile(r"(?<![\w$])([a-z][a-z0-9]*[A-Z][\w$]*)(?![\w$])")
_PASCAL = re.compile(r"\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+\b")
_JS_WORDS = frozenset(
    "abstract accessor apply assign asserts async await bigint bind boolean break call case catch "
    "class concat console const constructor continue debugger declare default delete describe else "
    "entries enum every expect expectTypeOf export extends false filter finally find findIndex "
    "flat flatMap forEach freeze from function globalThis hasOwnProperty implements import "
    "includes indexOf infer instanceof interface isArray isFinite isNaN join keyof keys match "
    "matchAll module namespace never null number object package padEnd padStart parseFloat "
    "parseInt private protected public push readonly reduce repeat replace replaceAll require "
    "return reverse satisfies slice some sort splice split startsWith static string stringify "
    "structuredClone super switch symbol test then this throw toBe toEqual toFixed toHaveLength "
    "toHaveProperty toLowerCase toMatchObject toStrictEqual toString toThrow toThrowError "
    "toUpperCase true type typeof undefined unique unknown valueOf values void while with yield "
    "Array ArrayBuffer AggregateError BigInt Boolean DataView Date Error EvalError Function "
    "Infinity Intl JavaScript JSON Math Number Object Promise Proxy RangeError ReferenceError "
    "Reflect RegExp String Symbol SyntaxError TypeError TypeScript URIError Uint8Array WeakMap "
    "WeakRef WeakSet TextEncoder TextDecoder PropertyKey getTime useFakeTimers "
    "setSystemTime".split()
)


def new_names(card: dict, known: set[str] = frozenset()) -> list[str]:
    text = card.get("new_behaviour", "") + " " + card.get("feature", "")
    candidates = set(_PASCAL.findall(text + " " + card.get("title", "")))
    for chunk in _SPAN.findall(text):
        candidates |= set(_CALLED.findall(chunk)) | set(_CAMEL.findall(chunk))
    existing = set(known)
    for symbol in card.get("touched_symbols", []):
        existing |= set(symbol.split("."))
    return sorted(n for n in candidates - existing - _JS_WORDS if len(n) >= 4 and not n.isupper())


def name_pattern(name: str) -> re.Pattern:
    n = re.escape(name)
    if not re.fullmatch(r"[A-Za-z][a-z]*", name):
        return re.compile(rf"(?<![\w$]){n}(?![\w$])")
    return re.compile(
        rf"\.{n}(?![\w$])|(?<![\w$.]){n}(?:<[^<>\n]*>)?\(|(?<![\w$]){n}\??\s*:"
        rf"|(?<![\w$]){n}\s*=(?![=>])|\b(?:function\*?|const|let|var|class|interface|type|enum)"
        rf"\s+{n}(?![\w$])|[\"']{n}[\"']"
    )


_IMPORT = re.compile(
    r"^[ \t]*import\s+(?:type\s+)?(?:(?P<clause>[^;\"'`]*?)\s*from\s*)?(?P<source>\"~*\"|'~*')",
    re.M,
)
_TEST_CALL = re.compile(
    r"(?<![\w$.])(?P<fn>test|it|describe)(?P<mods>(?:\s*\.\s*[A-Za-z_$][\w$]*)*)\s*\("
)
_TEST_TITLE = re.compile(r"r(\d+) ")
_SEED = r"\(\s*-?(?:0[xX][0-9a-fA-F_]+|\d[\d_]*)\s*\)"
_SEEDED = re.compile(
    rf"(?:const|let|var)\s+(?P<var>[A-Za-z_$][\w$]*)\s*=\s*(?:new\s+)?(?P<fn>[A-Za-z_$][\w$.]*)\s*{_SEED}"
)
_SEEDED_CALL = re.compile(rf"(?<![\w$.])(?P<fn>[A-Za-z_$][\w$.]*)\s*{_SEED}\s*[.(]")
_RANDOM = re.compile(r"rand|rng|seed", re.I)
_MATCHER = re.compile(r"\.\s*to[A-Z][\w$]*\s*\(")
_STRING = r"\"~*\"|'~*'|`[~\n]*`"
_STRINGS = re.compile(rf"(?:(?:{_STRING})\s*\+\s*)*(?:{_STRING})")
_ONE_STRING = re.compile(_STRING)


def _close(masked: str, i: int) -> int:
    depth = 0
    for j in range(i, len(masked)):
        if masked[j] in "([{":
            depth += 1
        elif masked[j] in ")]}":
            depth -= 1
            if depth == 0:
                return j
    return len(masked)


def _unescape(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def _title(text: str, masked: str, i: int) -> str | None:
    while i < len(masked) and masked[i].isspace():
        i += 1
    if i >= len(masked) or masked[i] not in "\"'`":
        return None
    value = text[i + 1 : _literal_end(text, i) - 1]
    return None if masked[i] == "`" and "${" in value else _unescape(value)


def _seeded(body: str) -> bool:
    for m in _SEEDED.finditer(body):
        named = _RANDOM.search(m["var"]) or _RANDOM.search(m["fn"])
        used = re.search(rf"(?<![\w$.]){re.escape(m['var'])}\s*[(.]", body[m.end() :])
        if named and used:
            return True
    return any(_RANDOM.search(m["fn"]) for m in _SEEDED_CALL.finditer(body))


def _line(masked: str, i: int) -> int:
    return masked.count("\n", 0, i) + 1


def _file_problems(
    path: str, text: str, *, package: str, exports: set[str], req_ids: set[str], examples: set[str]
) -> tuple[list[str], set[str], bool]:
    problems: list[str] = []
    covered: set[str] = set()
    property_test = False
    masked = _mask(text)
    imports = list(_IMPORT.finditer(masked))
    for m in imports:
        where = f"{path}:{_line(masked, m.start())}"
        source = text[m.start("source") + 1 : m.end("source") - 1]
        if source == "vitest" or source.startswith("node:"):
            continue
        if source != package and not source.startswith(package + "/"):
            problems.append(f"{where}: module-level import of {source} is not allowed")
            continue
        named = re.search(r"\{([^}]*)\}", m["clause"] or "")
        names = [
            re.sub(r"^type\s+", "", re.split(r"\s+as\s+", part.strip())[0])
            for part in (named[1].split(",") if named else [])
        ]
        missing = [n for n in names if n and n not in exports]
        if missing:
            problems.append(
                f"{where}: module-level import of {missing} from {source}; import the package as"
                " a namespace and reach what the change adds inside the test body"
            )
    calls = list(_TEST_CALL.finditer(masked))
    if all(m["fn"] == "describe" for m in calls):
        problems.append(f"{path}: no tests")
    for m in calls:
        where = f"{path}:{_line(masked, m.start())}"
        if m["mods"]:
            call = m["fn"] + re.sub(r"\s+", "", m["mods"])
            problems.append(
                f"{where}: {call}(...) is not allowed; write each test as a plain test(...) with"
                " a literal title"
            )
            continue
        title = _title(text, masked, m.end())
        if title is None:
            problems.append(f"{where}: {m['fn']}(...) needs a string literal title")
            continue
        if any(mark in title for mark in ("::", " > ", "[")):
            problems.append(
                f"{path}: title {title!r} contains '::', ' > ' or '[', which test ids reserve"
            )
            continue
        if m["fn"] == "describe":
            continue
        match = _TEST_TITLE.match(title)
        if not match:
            problems.append(f"{path}: test {title!r} is not named r<n> ...")
        elif f"R{match[1]}" not in req_ids:
            problems.append(f"{path}: test {title!r} names R{match[1]}, which the spec lacks")
        else:
            covered.add(f"R{match[1]}")
        body = masked[m.end() - 1 : _close(masked, m.end() - 1)]
        property_test = property_test or _seeded(body)
    skipped = [(m.start(), m.end()) for m in imports] + [
        (m.start(), _close(masked, m.end() - 1)) for m in _MATCHER.finditer(masked)
    ]
    for m in _STRINGS.finditer(masked):
        if any(start <= m.start() < end for start, end in skipped):
            continue
        parts = [
            text[s.start() + 1 : s.end() - 1]
            for s in _ONE_STRING.finditer(masked, m.start(), m.end())
        ]
        value = _unescape("".join(parts))
        if not any("${" in p for p in parts) and value in examples:
            problems.append(
                f"{path}:{_line(masked, m.start())}: reuses the instruction's example input"
                f" {value!r}"
            )
    return problems, covered, property_test


def check_tests(
    files: dict[str, str],
    *,
    existing: set[str],
    tests_dir: str,
    package: str,
    known: set[str],
    requirements: list[dict],
    instruction: str,
) -> list[str]:
    from factory.stages.testgen import _instruction_examples

    if not files:
        return ["no FILE blocks found"]
    problems: list[str] = []
    req_ids = {r["id"] for r in requirements}
    covered: set[str] = set()
    examples = _instruction_examples(instruction)
    exports = {k.rsplit(".", 1)[-1] for k in known}
    root = PurePosixPath(tests_dir).parts
    property_test = False
    for path, text in files.items():
        pure = PurePosixPath(path)
        if (
            pure.is_absolute()
            or ".." in pure.parts
            or pure.parts[: len(root)] != root
            or not pure.name.endswith(FEATURE_SUFFIX)
            or pure.name == FEATURE_SUFFIX
        ):
            problems.append(f"{path}: must be a new {tests_dir}/*{FEATURE_SUFFIX} file")
            continue
        if path in existing:
            problems.append(f"{path}: existing test files are never edited")
            continue
        found, tested, seeded = _file_problems(
            path, text, package=package, exports=exports, req_ids=req_ids, examples=examples
        )
        problems += found
        covered |= tested
        property_test = property_test or seeded
    missing = sorted(req_ids - covered, key=lambda r: int(r[1:]))
    if missing:
        problems.append(f"requirements without a test: {missing}")
    if not property_test:
        problems.append(
            "no test draws from a seeded random generator it creates, such as"
            " `const random = seeded(20261203)` (a property-style test)"
        )
    return problems

"""Test writer B: the `testgen_b` agent writes feature tests from the spec and the base repo.

B never sees the reference patch. Its files are checked deterministically against the rules
in PROMPT.md section 4, then collected in the task image (base checkout) to get node IDs. The
lists follow the requirement tags: tests for NEW and CHANGED requirements are fail_to_pass,
tests for PRESERVED requirements are pass_to_pass. Rejected attempts go back with their
problems, up to [testgen].attempts.
"""

from __future__ import annotations

import ast
import re
import shlex
import sys
import tempfile
from pathlib import Path, PurePosixPath

from factory import environment, prompts, testrun
from factory.agents.runner import stable_text
from factory.packager import hook_problems
from factory.stages import solve

_FILE = re.compile(
    r"^FILE:\s*(?P<path>\S+)\s*\n<<<<<<< CONTENT\n(?P<text>.*?)^>>>>>>> END\s*$", re.S | re.M
)
_TEST_NAME = re.compile(r"^test_r(\d+)_\w+$")
_LITERAL = re.compile(r"""(["'])((?:(?!\1).){3,})\1""")
STDLIB = set(sys.stdlib_module_names)


def parse_files(text: str) -> dict[str, str]:
    return {m["path"]: m["text"] for m in _FILE.finditer(text)}


def _tests(tree: ast.Module) -> list[ast.FunctionDef]:
    found = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test"):
            found.append(node)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            found += [
                n for n in node.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test")
            ]
    return found


def _module_imports(tree: ast.Module) -> list[tuple[str, list[str], int]]:
    """Every import that runs when the module loads: anywhere outside a function body, including
    inside `if`, `try` or `with` blocks at module or class level."""
    found = []

    def visit(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                continue
            if isinstance(child, ast.Import):
                found.extend((a.name, [], child.lineno) for a in child.names)
            elif isinstance(child, ast.ImportFrom):
                found.append((child.module or "", [a.name for a in child.names], child.lineno))
            visit(child)

    visit(tree)
    return found


def _folded_strings(tree: ast.AST) -> list[tuple[str, int]]:
    """String constants, with constant concatenations ("fir" + "st") folded into one."""
    out = []
    inner: set[int] = set()

    def fold(node: ast.AST) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = fold(node.left), fold(node.right)
            if left is not None and right is not None:
                inner.update({id(node.left), id(node.right)})
                return left + right
        return None

    for node in ast.walk(tree):
        if id(node) in inner:
            continue
        value = fold(node)
        if value is not None:
            out.append((value, getattr(node, "lineno", 0)))
    return out


def _ids_are_literal_strings(call: ast.Call) -> bool:
    ids = next((k.value for k in call.keywords if k.arg == "ids"), None)
    return isinstance(ids, ast.List | ast.Tuple) and all(
        isinstance(e, ast.Constant) and isinstance(e.value, str) for e in ids.elts
    )


def _uses_seeded_random(fn: ast.FunctionDef) -> bool:
    """random.Random(<constant>) created in this test and then used (a method called on it, or
    the name it is bound to read again)."""

    def seeded(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call)
            and ast.unparse(node.func).endswith("Random")
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Constant)
        )

    names = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Attribute) and seeded(node.value):
            return True  # random.Random(1).choice(...)
        if isinstance(node, ast.Assign) and seeded(node.value):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    return any(
        isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in names
        for n in ast.walk(fn)
    )


def _instruction_examples(instruction: str) -> set[str]:
    """Example inputs in the instruction's code: quoted literals and bare one-word spans."""
    spans = re.findall(r"`([^`]+)`", instruction)
    code = " ".join(spans) + " ".join(re.findall(r"```[^\n]*\n(.*?)```", instruction, re.S))
    quoted = {m[2] for m in _LITERAL.finditer(code)}
    bare_words = {s for s in spans if re.fullmatch(r"\w{3,}", s)}  # e.g. `first`
    return quoted | bare_words


def check(
    files: dict[str, str],
    *,
    existing: set[str],
    tests_dir: str,
    package: str,
    known: set[str],
    requirements: list[dict],
    instruction: str,
    rules=None,
) -> list[str]:
    """The PROMPT.md section-4 rules that can be decided without running anything.

    rules: the adapter (BANNED_TEST_CALLS, WRAPPING_CALLS, WIDTH_SETTINGS); repo API names live
    there, not here. A rule the code cannot decide (a test that passes for the wrong reason) is
    left to G2, which runs each feature test alone with and without the reference patch."""
    if hasattr(rules, "check_tests"):
        return rules.check_tests(
            files,
            existing=existing,
            tests_dir=tests_dir,
            package=package,
            known=known,
            requirements=requirements,
            instruction=instruction,
        )
    banned = getattr(rules, "BANNED_TEST_CALLS", ())
    wrapping = getattr(rules, "WRAPPING_CALLS", ())
    widths = getattr(rules, "WIDTH_SETTINGS", ())
    problems: list[str] = []
    if not files:
        return ["no FILE blocks found"]
    req_ids = {r["id"] for r in requirements}
    covered: set[str] = set()
    examples = _instruction_examples(instruction)
    property_test = False
    for path, text in files.items():
        pure = PurePosixPath(path)
        if (
            pure.parts[:1] != (tests_dir,)
            or ".." in pure.parts
            or not pure.name.startswith("test_")
            or pure.suffix != ".py"
        ):
            problems.append(f"{path}: must be a new {tests_dir}/test_*.py file")
            continue
        if path in existing:
            problems.append(f"{path}: existing test files are never edited")
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            problems.append(f"{path}: does not parse: {exc}")
            continue
        problems += hook_problems(path, text)
        for module, names, line in _module_imports(tree):
            top = module.split(".")[0]
            if top in STDLIB or top == "pytest" or (top == package and not names):
                continue
            if top == package:
                missing = [n for n in names if f"{module}.{n}" not in known]
                if missing:
                    problems.append(
                        f"{path}:{line}: module-level import of {missing} from {module}; "
                        "import what the change adds inside the test body"
                    )
                continue
            problems.append(f"{path}:{line}: module-level import of {module} is not allowed")
        tests = _tests(tree)
        if not tests:
            problems.append(f"{path}: no tests")
        for fn in tests:
            match = _TEST_NAME.match(fn.name)
            if not match:
                problems.append(f"{path}: {fn.name} is not named test_r<n>_...")
            elif f"R{match[1]}" not in req_ids:
                problems.append(f"{path}: {fn.name} names R{match[1]}, which the spec lacks")
            else:
                covered.add(f"R{match[1]}")
            property_test = property_test or _uses_seeded_random(fn)
            body = ast.get_source_segment(text, fn) or ""
            if (
                wrapping
                and any(w in body for w in wrapping)
                and not any(s in body or s in text.split("def ", 1)[0] for s in widths)
            ):
                problems.append(
                    f"{path}: {fn.name} renders wrapped output without setting the width "
                    f"explicitly (one of {list(widths)})"
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func)
                if name.endswith("mark.parametrize") and not _ids_are_literal_strings(node):
                    problems.append(
                        f"{path}:{node.lineno}: parametrize needs ids=[...] of literal strings"
                    )
                for call in banned:
                    if name.endswith(call):
                        problems.append(
                            f"{path}:{node.lineno}: {call} is not allowed; use tmp_path"
                        )
        for value, line in _folded_strings(tree):
            if value in examples:
                problems.append(f"{path}:{line}: reuses the instruction's example input {value!r}")
    missing = sorted(req_ids - covered, key=lambda r: int(r[1:]))
    if missing:
        problems.append(f"requirements without a test: {missing}")
    if not property_test:
        problems.append("no test uses random.Random(<fixed seed>) (a property-style test)")
    return problems


def collect(image: str, workdir: str, adapter, files: dict[str, str]) -> tuple[list[str], str]:
    """Node IDs of the new tests, collected on the base checkout in the task image."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        cmd = testrun.collect_cmd(adapter, sorted(files))
        script = f"cp -R /new/. {workdir}/ && {shlex.join(cmd)}"
        p = environment.docker_run(
            [
                "--rm",
                "--network",
                "none",
                "-w",
                workdir,
                "-v",
                f"{root}:/new:ro",
                image,
                "bash",
                "-c",
                script,
            ],
            timeout=900,
        )
    ids = testrun.parse_collected(adapter, p.stdout, workdir)
    return ids, "" if p.returncode == 0 and ids else p.stdout[-2000:] + p.stderr[-1000:]


# G6 needs a wrong patch that passes some of its requirement's tests and fails others, which a
# requirement with a single test cannot show (M4 review 2, finding 2).
MIN_TESTS_PER_NEW = 2


def thin_requirements(nodeids: list[str], requirements: list[dict]) -> list[str]:
    """Problems for NEW requirements with fewer than MIN_TESTS_PER_NEW collected test functions
    (parametrised cases of one function count once; R-ids parsed as G5 and G6 parse them)."""
    from factory.gates.trace import requirement_of
    from factory.gates.wrong_impl import test_function

    functions: dict[str, set[tuple[str, str]]] = {}
    for nodeid in nodeids:
        if rid := requirement_of(nodeid):
            # (file, function name), ignoring the class: a subclass re-running an inherited
            # test, or one name in two classes, is still one function (M4 review 4).
            name = test_function(nodeid).split("::")[-1]
            functions.setdefault(rid, set()).add((nodeid.split("::", 1)[0], name))
    return [
        f"{r['id']} (NEW) has {len(functions.get(r['id'], ()))} test function(s); it needs at"
        f" least {MIN_TESTS_PER_NEW} (parametrised cases of one function count once)"
        for r in requirements
        if r["tag"] == "NEW" and len(functions.get(r["id"], ())) < MIN_TESTS_PER_NEW
    ]


def split_lists(nodeids: list[str], requirements: list[dict]) -> tuple[list[str], list[str]]:
    from factory.gates.trace import requirement_of

    tags = {r["id"]: r["tag"] for r in requirements}
    f2p, p2p = [], []
    for nodeid in nodeids:
        (p2p if tags.get(requirement_of(nodeid)) == "PRESERVED" else f2p).append(nodeid)
    return sorted(f2p), sorted(p2p)


def messages(config: dict, adapter, instruction: str, card: dict, files: dict[str, str]):
    base = solve.messages(config, adapter, instruction, card, files)[0]["content"]
    sources = (
        base.split("## Current source files", 1)[1]
        if "## Current source files" in base
        else "(none)"
    )
    template = prompts.path(adapter, "testgen").read_text()
    prompt = template.format(
        package=adapter.PACKAGE,
        base_commit=config["repo"]["base_commit"],
        tests_dir=adapter.TESTS_DIR,
        instruction=instruction,
        sources=sources.strip(),
    )
    return [{"role": "user", "content": prompt}]


def write_tests(
    runner,
    config: dict,
    adapter,
    spec: dict,
    card: dict,
    files: dict[str, str],
    known: set[str],
    image: str,
) -> dict:
    """spec is the spec stage's result (instruction and requirements)."""
    msgs = messages(config, adapter, spec["instruction"], card, files)
    existing = {p for p in files if p.startswith(adapter.TESTS_DIR + "/")}
    attempts = []
    for _ in range(config["testgen"]["attempts"]):
        reply = runner.run("testgen_b", msgs)
        written = parse_files(reply.text)
        problems = check(
            written,
            rules=adapter,
            existing=existing,
            tests_dir=adapter.TESTS_DIR,
            package=adapter.PACKAGE,
            known=known,
            requirements=spec["requirements"],
            instruction=spec["instruction"],
        )
        nodeids: list[str] = []
        if not problems:
            nodeids, error = collect(image, config["environment"]["workdir"], adapter, written)
            if error:
                problems.append(f"collection failed on the base checkout:\n{stable_text(error)}")
            else:
                problems += thin_requirements(nodeids, spec["requirements"])
        attempts.append(
            {"cache_key": reply.cache_key, "files": sorted(written), "problems": problems}
        )
        if not problems:
            f2p, p2p = split_lists(nodeids, spec["requirements"])
            return {
                "ok": True,
                "files": written,
                "fail_to_pass": f2p,
                "pass_to_pass": p2p,
                "attempts": attempts,
            }
        msgs = [
            *msgs,
            {"role": "assistant", "content": reply.text},
            {
                "role": "user",
                "content": "Rejected:\n- "
                + "\n- ".join(problems)
                + "\nReply again with every file in full.",
            },
        ]
    return {"ok": False, "files": {}, "fail_to_pass": [], "pass_to_pass": [], "attempts": attempts}

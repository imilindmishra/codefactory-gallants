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
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

from factory.stages import solve

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "testgen.md"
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


def _module_imports(tree: ast.Module) -> list[tuple[str, list[str]]]:
    out = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            out += [(a.name, []) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            out.append((node.module or "", [a.name for a in node.names]))
    return out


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
) -> list[str]:
    """Every rule from PROMPT.md section 4 that can be decided without running anything."""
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
        for module, names in _module_imports(tree):
            top = module.split(".")[0]
            if top in STDLIB or top == "pytest" or (top == package and not names):
                continue
            if top == package:
                missing = [n for n in names if f"{module}.{n}" not in known]
                if missing:
                    problems.append(
                        f"{path}: module-level import of {missing} from {module}; "
                        "import what the change adds inside the test body"
                    )
                continue
            problems.append(f"{path}: module-level import of {module} is not allowed")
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
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func)
                if name.endswith("mark.parametrize") and not any(
                    k.arg == "ids" for k in node.keywords
                ):
                    problems.append(f"{path}:{node.lineno}: parametrize without explicit ids=")
                if name.endswith("isolated_filesystem"):
                    problems.append(f"{path}:{node.lineno}: use tmp_path, not isolated_filesystem")
                if name.endswith("Random") and node.args and isinstance(node.args[0], ast.Constant):
                    property_test = True
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and (node.value in examples)
            ):
                problems.append(
                    f"{path}:{node.lineno}: reuses the instruction's example input {node.value!r}"
                )
    missing = sorted(req_ids - covered, key=lambda r: int(r[1:]))
    if missing:
        problems.append(f"requirements without a test: {missing}")
    if not property_test:
        problems.append("no property-style test driven by random.Random(<fixed seed>)")
    return problems


def collect(image: str, workdir: str, adapter, files: dict[str, str]) -> tuple[list[str], str]:
    """Node IDs of the new tests, collected on the base checkout in the task image."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        paths = " ".join(shlex.quote(p) for p in sorted(files))
        script = (
            f"cp -R /new/. {workdir}/ && {shlex.join(adapter.TEST_CMD)} --collect-only -q {paths}"
        )
        p = subprocess.run(
            [
                "docker",
                "run",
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
            capture_output=True,
            text=True,
        )
    ids = [line for line in p.stdout.splitlines() if "::" in line]
    return ids, "" if p.returncode == 0 and ids else p.stdout[-2000:] + p.stderr[-1000:]


def split_lists(nodeids: list[str], requirements: list[dict]) -> tuple[list[str], list[str]]:
    tags = {r["id"]: r["tag"] for r in requirements}
    f2p, p2p = [], []
    for nodeid in nodeids:
        name = nodeid.split("::")[-1].split("[")[0]
        rid = f"R{_TEST_NAME.match(name)[1]}"
        (p2p if tags[rid] == "PRESERVED" else f2p).append(nodeid)
    return sorted(f2p), sorted(p2p)


def messages(config: dict, adapter, instruction: str, card: dict, files: dict[str, str]):
    base = solve.messages(config, adapter, instruction, card, files)[0]["content"]
    sources = (
        base.split("## Current source files", 1)[1]
        if "## Current source files" in base
        else "(none)"
    )
    prompt = PROMPT.read_text().format(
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
                problems.append(f"collection failed on the base checkout:\n{error}")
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

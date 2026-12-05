"""Solver A: the `solver_a` agent edits the repo; the reference patch is made in the container.

The agent replies with search/replace edit blocks. Deterministic code applies them (a block must
match exactly once; paths stay inside the repo and outside its tests and venv), then, in the
task image, turns the edits into a git patch and runs the repo's whole suite as the verifier's
unprivileged user. The attempt succeeds only if every stable test still passes. A failed attempt
goes back to the agent with its errors, up to [solve].attempts times.
"""

from __future__ import annotations

import ast
import json
import re
import shlex
import tempfile
from pathlib import Path, PurePosixPath

from factory import environment, packager, patch_guard, prompts, testrun
from factory.agents.runner import stable_text
from factory.evidence import trials

_BLOCK = re.compile(
    r"^FILE:\s*(?P<path>\S+)\s*\n<<<<<<< SEARCH\n(?P<search>.*?)^=======\n"
    r"(?P<replace>.*?)^>>>>>>> REPLACE\s*$",
    re.S | re.M,
)


class EditError(ValueError):
    pass


def parse_edits(text: str) -> list[dict]:
    edits = [m.groupdict() for m in _BLOCK.finditer(text)]
    if not edits:
        raise EditError(
            "no edit blocks found (expected FILE: / <<<<<<< SEARCH / ======= / >>>>>>> REPLACE)"
        )
    return edits


# Files that change how tests run rather than what the library does; never edited by an agent.
HOOK_NAMES = {"conftest.py", "sitecustomize.py", "usercustomize.py"}


def _check_path(
    path: str, tests_dir: str, protected: tuple[str, ...], forbidden: tuple[str, ...] = ()
) -> str:
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts or not pure.parts:
        raise EditError(f"{path}: path must be relative and inside the repository")
    top = pure.parts[0]
    if testrun.is_protected((tests_dir,), pure.as_posix()):
        raise EditError(f"{path}: edits under {tests_dir}/ are not allowed")
    if top == ".git" or testrun.is_protected(protected, pure.as_posix()):
        raise EditError(f"{path}: edits under {top}/ are not allowed")
    if pure.as_posix() in forbidden:
        raise EditError(f"{path}: the test configuration is not editable")
    if pure.name in HOOK_NAMES or pure.suffix == ".pth":
        raise EditError(f"{path}: {pure.name} changes how tests run and is not editable")
    return pure.as_posix()


def apply_edits(
    files: dict[str, str],
    edits: list[dict],
    tests_dir: str,
    protected: tuple[str, ...],
    forbidden: tuple[str, ...] = (),
) -> dict[str, str]:
    """The changed files after applying every edit; raises EditError naming the first problem.
    forbidden: exact paths (the repo's pytest config) that may never be edited."""
    changed: dict[str, str] = {}
    for edit in edits:
        path = _check_path(edit["path"], tests_dir, protected, forbidden)
        current = changed.get(path, files.get(path))
        search, replace = edit["search"], edit["replace"]
        if not search.strip():
            if current is not None:
                raise EditError(f"{path}: SEARCH is empty but the file exists")
            changed[path] = replace
            continue
        if current is None:
            raise EditError(f"{path}: no such file")
        count = current.count(search)
        if count != 1:
            raise EditError(f"{path}: SEARCH text matches {count} times (must match once)")
        changed[path] = current.replace(search, replace, 1)
    return changed


def check_in_container(
    image: str, workdir: str, adapter, changed: dict[str, str], stable: list[str]
) -> dict:
    """Write the changed files into the image's checkout, make the patch, run the whole suite as
    the unprivileged user and report every stable test that did not pass."""
    uid = packager.RUN_UID
    run_args = testrun.run_args(adapter, "/out/junit.xml", testrun.solve_targets(adapter))
    with tempfile.TemporaryDirectory() as tmp:
        edits_dir, out = Path(tmp) / "edits", Path(tmp) / "out"
        for rel, text in changed.items():
            (edits_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            (edits_dir / rel).write_text(text)
        edits_dir.mkdir(exist_ok=True)
        out.mkdir()
        out.chmod(0o777)
        script = (
            f"cp -R /edits/. {workdir}/ && git add -A && git diff --cached --binary"
            f" --no-ext-diff --no-textconv > /out/solution.patch || exit 3;"
            f" setpriv --reuid={uid} --regid={uid} --clear-groups -- env HOME=/tmp"
            f" {shlex.join([*adapter.TEST_CMD, *run_args])}"
            " > /out/pytest.txt 2>&1;"
            f" chmod -R a+rwX /out"
        )
        p = environment.docker_run(
            [
                "--rm",
                "--network",
                "none",
                "-w",
                workdir,
                "-v",
                f"{edits_dir}:/edits:ro",
                "-v",
                f"{out}:/out",
                image,
                "bash",
                "-c",
                script,
            ],
            timeout=900,
        )
        if p.returncode == 3 or not (out / "solution.patch").exists():
            return {"ok": False, "patch": "", "error": f"could not make the patch: {p.stderr}"}
        patch = (out / "solution.patch").read_text()
        junit = out / "junit.xml"
        if not junit.exists():
            tail = (out / "pytest.txt").read_text()[-2000:] if (out / "pytest.txt").exists() else ""
            return {"ok": False, "patch": patch, "error": f"the suite did not run:\n{tail}"}
        records, broken = trials.classify(junit.read_text(), stable)
        failed = {n: r for n, r in records.items() if r["outcome"] != "passed"}
        return {
            "ok": bool(patch) and not failed,
            "patch": patch,
            "regressions_failed": failed,
            "collection_errors": broken,
            "error": "" if patch else "the edits changed nothing",
        }


def messages(
    config: dict, adapter, instruction: str, card: dict, files: dict[str, str]
) -> list[dict]:
    """The instruction plus the full source of every module holding a touched symbol."""
    suffix = testrun.source_suffix(adapter)
    modules = []
    for name in card.get("touched_symbols", []):
        parts = name.split(".")[1:]
        for i in range(len(parts), 0, -1):
            for candidate in (
                "/".join(parts[:i]) + suffix,
                "/".join(parts[:i]) + "/__init__" + suffix,
            ):
                path = f"{adapter.SOURCE_DIR}/{candidate}"
                if path in files and path not in modules:
                    modules.append(path)
                    break
            else:
                continue
            break
    fence = testrun.code_fence(adapter)
    sources = "\n\n".join(f"### {p}\n```{fence}\n{files[p]}\n```" for p in modules)
    limit = testrun.source_limit(adapter)
    if len(sources) > limit:
        sources = sources[:limit] + "\n[truncated]"
    template = prompts.path(adapter, "solve").read_text()
    prompt = template.format(
        package=adapter.PACKAGE,
        base_commit=config["repo"]["base_commit"],
        tests_dir=adapter.TESTS_DIR,
        instruction=instruction,
        sources=sources or "(none)",
    )
    return [{"role": "user", "content": prompt}]


def feedback(attempt: dict) -> str:
    return stable_text(_feedback(attempt))


def _feedback(attempt: dict) -> str:
    if attempt.get("edit_error"):
        return f"Your edits could not be applied: {attempt['edit_error']}. Reply again with edits."
    lines = [f"Applied, but {attempt.get('error') or 'existing tests failed'}:"]
    for nodeid, record in list(attempt.get("regressions_failed", {}).items())[:20]:
        lines.append(f"- {nodeid}: {record.get('message', record['outcome'])}")
    lines.append("Reply again with a complete set of edit blocks against the ORIGINAL files.")
    return "\n".join(lines)


def solve(
    runner,
    config: dict,
    adapter,
    instruction: str,
    card: dict,
    files: dict[str, str],
    image: str,
    stable: list[str],
    max_superseded: int = 0,
) -> dict:
    """max_superseded > 0 only for specs with a CHANGED requirement: up to that many existing
    stable tests may fail with the patch and are returned as `superseded` ({node id: failure
    message}), but only if every one is an assertion failure in a test that exercises a touched
    symbol (see `supersedable`). Anything else still fails the attempt."""
    msgs = messages(config, adapter, instruction, card, files)
    protected = testrun.protected(adapter)
    attempts = []
    for _ in range(config["solve"]["attempts"]):
        reply = runner.run("solver_a", msgs)
        attempt: dict = {"cache_key": reply.cache_key}
        try:
            changed = apply_edits(
                files,
                parse_edits(reply.text),
                adapter.TESTS_DIR,
                protected,
                (adapter.TEST_CONFIG,),
            )
        except EditError as exc:
            attempt |= {"ok": False, "edit_error": str(exc)}
        else:
            attempt |= {"files": sorted(changed)} | check_in_container(
                image, config["environment"]["workdir"], adapter, changed, stable
            )
            # The reference patch passes the same guard as an agent's patch in test.sh.
            guard = patch_guard.violations(attempt.get("patch", ""), adapter.TESTS_DIR)
            if guard:
                attempt |= {"ok": False, "error": "patch guard: " + "; ".join(guard)}
        failed = attempt.get("regressions_failed") or {}
        superseded = {n: r.get("message", "") for n, r in failed.items()}
        tolerated = (
            not attempt["ok"]
            and attempt.get("patch")
            and not attempt.get("error")
            and not attempt.get("collection_errors")
            and 0 < len(failed) <= max_superseded
            and all(supersedable(n, r, card, files) for n, r in failed.items())
        )
        attempts.append({k: v for k, v in attempt.items() if k != "patch"})
        if attempt["ok"] or tolerated:
            return {
                "ok": True,
                "patch": attempt["patch"],
                "changed": changed,
                "superseded": superseded if tolerated else {},
                "attempts": attempts,
            }
        msgs = [
            *msgs,
            {"role": "assistant", "content": reply.text},
            {"role": "user", "content": feedback(attempt)},
        ]
    return {"ok": False, "patch": "", "attempts": attempts}


def _test_source(nodeid: str, files: dict[str, str]) -> str:
    """Source of the test function a node ID names (top level or inside a class), or ""."""
    path, _, rest = nodeid.partition("::")
    if path not in files:
        return ""
    names = rest.split("[", 1)[0].split("::")
    nodes = ast.parse(files[path]).body
    node = None
    for name in names:
        node = next((n for n in nodes if getattr(n, "name", None) == name), None)
        if node is None:
            return ""
        nodes = getattr(node, "body", [])
    return ast.get_source_segment(files[path], node) or ""


def supersedable(nodeid: str, record: dict, card: dict, files: dict[str, str]) -> bool:
    """An existing test may move to superseded.json only if it failed on an assertion (it
    asserts the old behaviour) and its source names one of the card's touched symbols."""
    if record.get("outcome") != "failed" or record.get("kind") != "assertion":
        return False
    names = set()
    for symbol in card.get("touched_symbols", []):
        parts = symbol.split(".")
        names.add(parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1])
    source = _test_source(nodeid, files)
    return any(re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", source) for n in names if n)


def stable_ids(root: Path) -> list[str]:
    return json.loads((root / "reports" / "stable_tests.json").read_text())

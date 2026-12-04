"""Gates G1-G3 (PROMPT.md section 5). Each returns {"gate", "pass", "checks"} and the caller
writes it as evidence. Deterministic code decides; nothing here asks a model.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import shlex
import subprocess
import tempfile
import tomllib
from pathlib import Path

from factory import environment, harbor, packager, testrun
from factory.evidence import provenance, trials
from factory.gates import determinism, mutation, trace, wrong_impl

# Static scan of feature tests (AST, so API names such as `password_option` or `tokens` are not
# mistaken for secrets): network modules, network tools run as subprocesses, credential reads.
NETWORK_MODULES = {
    "socket",
    "ssl",
    "http",
    "urllib",
    "requests",
    "httpx",
    "aiohttp",
    "smtplib",
    "ftplib",
    "telnetlib",
    "poplib",
    "imaplib",
    "xmlrpc",
    "websocket",
    "websockets",
    "paramiko",
}
NETWORK_TOOLS = re.compile(r"\b(curl|wget|nc|ncat|ssh|scp|rsync|telnet|ping|pip|git)\b")
PROCESS_CALLS = {"system", "popen", "run", "call", "check_call", "check_output", "Popen"}
CREDENTIAL_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)", re.IGNORECASE)
# Feature tests in other languages (JavaScript/TypeScript) get a text scan: network modules,
# fetch/WebSocket, child processes and any environment read.
# ponytail: regex, not a parser; a computed import name gets past it.
SCRIPT_NETWORK = re.compile(
    r"""(?:from\s+|require\(\s*|import\(\s*)["'](?:node:)?(?:https?|http2|net|tls|dgram|dns"""
    r"""|child_process)["']|\bfetch\s*\(|\bWebSocket\b|\bprocess\.env\b"""
)

# A patch line long enough and code-like enough that finding it in instruction.md means the
# instruction leaks the solution. Short lines (public names, signatures) are allowed.
MIN_COPIED_LINE = 30
CODE_CHARS = set("()=[]:{}")


def _check(passed: bool, detail) -> dict:
    return {"pass": bool(passed), "detail": detail}


def _result(gate: str, checks: dict) -> dict:
    return {"gate": gate, "pass": all(c["pass"] for c in checks.values()), "checks": checks}


def _lists(task: Path) -> tuple[list[str], list[str]]:
    tests = task / "tests"
    return (
        json.loads((tests / "fail_to_pass.json").read_text()),
        json.loads((tests / "pass_to_pass.json").read_text()),
    )


def _squash(text: str) -> str:
    return "".join(text.split())


def copied_patch_lines(patch: str, instruction: str) -> list[str]:
    """Added patch lines that appear in the instruction, ignoring all whitespace differences."""
    added = (line[1:].strip() for line in patch.splitlines() if line.startswith("+"))
    squashed = _squash(instruction)
    return sorted(
        {
            line
            for line in added
            if not line.startswith("++")
            and len(line) >= MIN_COPIED_LINE
            and CODE_CHARS & set(line)
            and _squash(line) in squashed
        }
    )


def _strings(node: ast.AST) -> list[str]:
    return [
        n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def network_or_secret_uses(feature_dir: Path) -> list[str]:
    hits = []
    for path in sorted(p for p in feature_dir.rglob("*") if p.is_file() and p.suffix != ".py"):
        for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            if found := SCRIPT_NETWORK.search(line):
                hits.append(f"{path.relative_to(feature_dir)}:{n}: {found[0]}")
    for path in sorted(feature_dir.rglob("*.py")):
        rel = path.relative_to(feature_dir)
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError as exc:
            hits.append(f"{rel}: does not parse: {exc}")
            continue
        for node in ast.walk(tree):
            where = f"{rel}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.Import | ast.ImportFrom):
                names = (
                    [a.name for a in node.names]
                    if isinstance(node, ast.Import)
                    else [node.module or ""]
                )
                for name in names:
                    if name.split(".")[0] in NETWORK_MODULES:
                        hits.append(f"{where}: imports {name}")
            elif isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                args = " ".join(_strings(node))
                if name in PROCESS_CALLS and NETWORK_TOOLS.search(args):
                    hits.append(f"{where}: runs a network tool: {args[:80]}")
                if name in {"getenv", "get"} and any(
                    CREDENTIAL_NAME.search(a) for a in _strings(node)
                ):
                    target = ast.unparse(func)
                    if "environ" in target or name == "getenv":
                        hits.append(f"{where}: reads a credential from the environment")
            elif isinstance(node, ast.Subscript) and "environ" in ast.unparse(node.value):
                if any(CREDENTIAL_NAME.search(a) for a in _strings(node.slice)):
                    hits.append(f"{where}: reads a credential from the environment")
    return hits


def static_checks(task: Path) -> dict:
    """The G1 checks that need neither Docker nor Harbor."""
    meta = tomllib.loads((task / "task.toml").read_text())["metadata"]
    dockerfile_sha = hashlib.sha256((task / "environment" / "Dockerfile").read_bytes()).hexdigest()
    f2p, p2p = _lists(task)
    copied = copied_patch_lines(
        (task / "solution" / "solution.patch").read_text(), (task / "instruction.md").read_text()
    )
    network = network_or_secret_uses(task / "tests" / "feature")
    commit = meta.get("base_commit", "")
    return {
        "dockerfile_hash_matches_task_toml": _check(
            meta.get("dockerfile_sha256") == dockerfile_sha,
            {"task_toml": meta.get("dockerfile_sha256"), "dockerfile": dockerfile_sha},
        ),
        "base_commit_is_full_sha": _check(bool(environment.SHA.match(commit)), commit),
        "lists_disjoint_and_nonempty": _check(
            bool(f2p) and not set(f2p) & set(p2p),
            {"fail_to_pass": len(f2p), "pass_to_pass": len(p2p)},
        ),
        "no_network_or_credentials_in_tests": _check(not network, network),
        "no_patch_code_in_instruction": _check(not copied, copied),
    }


def apply_exit(stdout: str) -> str | None:
    """The exit code `git apply --check` itself reported; None if it never ran."""
    found = re.search(r"^APPLY_EXIT=(\d+)$", stdout, re.M)
    return found[1] if found else None


def package_image(task: Path) -> tuple[int, str, str]:
    """Build the image from the package's own Dockerfile (layers shared with earlier builds)."""
    dockerfile = (task / "environment" / "Dockerfile").read_text()
    tag = "factory-gate:" + hashlib.sha256(dockerfile.encode()).hexdigest()[:12]
    rc, tail = environment.build(dockerfile, tag)
    return rc, tail, tag


def g1(task: Path, adapter, workdir: str) -> dict:
    checks = {"harbor_lint_clean": _check(not (lint := harbor.lint(task)), lint)}
    checks |= static_checks(task)
    rc, tail, tag = package_image(task)
    checks["image_builds"] = _check(rc == 0, tail if rc else tag)
    if rc:
        return _result("G1", checks)
    collect = testrun.collect_cmd(
        adapter,
        [f"{workdir}/{adapter.TESTS_DIR}"],
        f"/tests/config/{adapter.TEST_CONFIG}",
        workdir,
    )
    script = (
        f"git apply --check --binary /solution/solution.patch; echo APPLY_EXIT=$?; "
        f"git apply --binary /solution/solution.patch || exit 10; "
        f"tar -xf /tests/pristine_tests.tar -C {workdir} && cp -R /tests/feature/. {workdir}/ && "
        f"{shlex.join(collect)}"
    )
    p = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "-w", workdir]
        + ["-v", f"{(task / 'tests').resolve()}:/tests:ro"]
        + ["-v", f"{(task / 'solution').resolve()}:/solution:ro", tag, "bash", "-c", script],
        capture_output=True,
        text=True,
        errors="replace",
    )
    code = apply_exit(p.stdout)
    checks["patch_applies_to_clean_checkout"] = _check(
        code == "0", {"apply_exit": code, "stderr": p.stderr[-500:]}
    )
    collected = set(testrun.parse_collected(adapter, p.stdout, workdir))
    f2p, p2p = _lists(task)
    not_collected = sorted(set(f2p + p2p) - collected)
    checks["every_listed_test_is_collected"] = _check(
        p.returncode == 0 and not not_collected,
        {"collected": len(collected), "not_collected": not_collected[:50], "exit": p.returncode},
    )
    return _result("G1", checks)


def run_alone(task: Path, adapter, workdir: str, f2p: list[str]) -> dict[str, dict]:
    """Each feature test run on its own, under the verifier's conditions: first on the pristine
    checkout (nop), then with only the reference patch applied (oracle)."""
    rc, tail, tag = package_image(task)
    if rc:
        raise RuntimeError(f"image build failed:\n{tail}")
    uid = packager.RUN_UID

    def each(phase: str) -> str:
        return "".join(
            f"setpriv --reuid={uid} --regid={uid} --clear-groups -- env HOME=/tmp "
            + shlex.join(adapter.TEST_CMD)
            + " "
            + " ".join(
                testrun.run_args(
                    adapter,
                    f"/out/{phase}_{i}.xml",
                    [shlex.join(testrun.select_args(adapter, nodeid))],
                    f"/tests/config/{adapter.TEST_CONFIG}",
                    workdir,
                )
            )
            + " > /dev/null 2>&1; "
            for i, nodeid in enumerate(f2p, 1)
        )

    script = (
        f"tar -xf /tests/pristine_tests.tar -C {workdir} && cp -R /tests/feature/. {workdir}/"
        f" || exit 3; {each('nop')}git apply --binary /solution/solution.patch"
        f" || exit 4; {each('oracle')}"
    )
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        out.chmod(0o777)
        p = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "-w", workdir, "-v", f"{out}:/out"]
            + ["-v", f"{(task / 'tests').resolve()}:/tests:ro"]
            + ["-v", f"{(task / 'solution').resolve()}:/solution:ro", tag]
            + ["bash", "-c", script],
            capture_output=True,
            text=True,
            errors="replace",
        )
        if p.returncode in (3, 4):
            raise RuntimeError(f"isolated runs could not set up (exit {p.returncode}): {p.stderr}")
        results = {}
        for i, nodeid in enumerate(f2p, 1):
            results[nodeid] = {}
            for phase in ("nop", "oracle"):
                junit = out / f"{phase}_{i}.xml"
                record = (
                    trials.classify(junit.read_text(), [nodeid])[0][nodeid]
                    if junit.exists()
                    else {"outcome": "missing"}
                )
                results[nodeid][phase] = record
    return results


def judge_g2(ev: dict, f2p: list[str], p2p: list[str], alone: dict[str, dict]) -> dict:
    alone_not_failing = {
        n: alone.get(n, {}).get("nop")
        for n in f2p
        if alone.get(n, {}).get("nop", {}).get("outcome") != "failed"
    }
    wrong_kind = {
        n: trials.failure_label(alone[n]["nop"])
        for n in f2p
        if n not in alone_not_failing
        and trials.failure_label(alone[n]["nop"]) not in trials.ACCEPTED_NOP_FAILURES
    }
    oracle_alone_not_passing = {
        n: alone.get(n, {}).get("oracle")
        for n in f2p
        if alone.get(n, {}).get("oracle", {}).get("outcome") != "passed"
    }
    alone_checks = {
        "every_feature_test_fails_on_its_own": _check(not alone_not_failing, alone_not_failing),
        # The failure must point at the missing feature: an accepted kind under nop, and the same
        # test passing on its own once only the reference patch is applied.
        "failure_is_the_missing_feature": _check(
            not wrong_kind and not oracle_alone_not_passing,
            {
                "accepted": sorted(trials.ACCEPTED_NOP_FAILURES),
                "wrong_kind": wrong_kind,
                "not_passing_alone_with_reference_patch": oracle_alone_not_passing,
            },
        ),
    }
    records = ev.get("fail_to_pass", {})
    not_failing = {n: r for n, r in records.items() if r.get("outcome") != "failed"}
    feature_modules = sorted({n.split("::", 1)[0] for n in f2p})
    return _result(
        "G2",
        {
            "trial_ran": _check(
                ev.get("exception") is None and ev.get("junit_found"), ev.get("exception")
            ),
            "reward_is_zero": _check(ev.get("reward") == 0.0, ev.get("reward")),
            "reward_matches_junit": _check(
                ev.get("reward_consistent") is True, ev.get("reward_recomputed")
            ),
            # Failed in the test body (a JUnit <failure>), not an error, skip, xfail or
            # collection problem; the kind (missing_symbol, assertion, ...) is recorded.
            "every_feature_test_fails_in_its_body": _check(
                len(records) == len(f2p) and not not_failing,
                {"not_failing": not_failing, "kinds": ev.get("fail_to_pass_counts")},
            ),
            "no_collection_errors": _check(
                not ev.get("collection_errors"),
                {"errors": ev.get("collection_errors"), "feature_modules": feature_modules},
            ),
            "every_regression_test_passes": _check(
                ev.get("pass_to_pass_counts") == {"passed": len(p2p)},
                {
                    "counts": ev.get("pass_to_pass_counts"),
                    "not_passed": ev.get("pass_to_pass_not_passed"),
                },
            ),
        }
        | alone_checks,
    )


def judge_g3(runs: list[dict], f2p: list[str], p2p: list[str]) -> dict:
    fingerprints = {r.get("reported_ids_sha256") for r in runs}
    return _result(
        "G3",
        {
            "three_runs": _check(len(runs) == 3, len(runs)),
            "every_run_rewards_one": _check(
                all(r.get("reward") == 1.0 for r in runs), [r.get("reward") for r in runs]
            ),
            "rewards_match_junit": _check(
                all(r.get("reward_consistent") is True for r in runs), None
            ),
            "everything_passes": _check(
                all(
                    r.get("fail_to_pass_counts") == {"passed": len(f2p)}
                    and r.get("pass_to_pass_counts") == {"passed": len(p2p)}
                    for r in runs
                ),
                [(r.get("fail_to_pass_counts"), r.get("pass_to_pass_counts")) for r in runs],
            ),
            "identical_test_id_sets": _check(
                len(fingerprints) == 1 and None not in fingerprints, sorted(map(str, fingerprints))
            ),
        },
    )


def g2(task: Path, evidence: Path, adapter, workdir: str, prov: dict) -> dict:
    ev = trials.run_and_record(task, "nop", evidence / "G2_nop.json", "G2 nop", prov)
    f2p, p2p = _lists(task)
    alone = run_alone(task, adapter, workdir, f2p)
    record = {"provenance": prov, "tests": alone}
    (evidence / "G2_alone.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return judge_g2(ev, f2p, p2p, alone)


def g3(task: Path, evidence: Path, prov: dict) -> dict:
    runs = [
        trials.run_and_record(
            task, "oracle", evidence / f"G3_oracle_{i}.json", f"G3 oracle {i}", prov
        )
        for i in (1, 2, 3)
    ]
    return judge_g3(runs, *_lists(task))


def g4(task: Path, adapter, workdir: str, evidence: Path, prov: dict) -> dict:
    runs, observed = determinism.run(task, adapter, workdir)
    record = {"provenance": prov, "runs": runs, "effects": observed}
    (evidence / "G4_runs.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return determinism.judge(runs, *_lists(task), observed, determinism.variants(adapter))


def g5(task: Path, evidence: Path, adapter, workdir: str, prov: dict) -> dict:
    rc, tail, image = package_image(task)
    if rc:
        raise RuntimeError(f"image build failed:\n{tail}")
    prov = prov | {"inputs": provenance.input_hashes(evidence, trace.INPUTS)}
    collected = trace.collect_feature_tests(task, adapter, workdir, image)
    return trace.g5(task, evidence, collected) | {"provenance": prov}


def g6(task: Path, evidence: Path, prov: dict) -> dict:
    rc, tail, image = package_image(task)
    if rc:
        raise RuntimeError(f"image build failed:\n{tail}")
    # The wrong patches live outside the package: hash them in, so changing one makes G6 stale.
    prov = prov | {"inputs": provenance.input_hashes(evidence, wrong_impl.inputs(task))}
    results = wrong_impl.run(task, evidence, image)
    record = {"provenance": prov, "results": results}
    (evidence / "G6_runs.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return wrong_impl.judge(results) | {"provenance": prov}


def g7(task: Path, evidence: Path, prov: dict, adapter, workdir: str, root: Path) -> dict:
    rc, tail, image = package_image(task)
    if rc:
        raise RuntimeError(f"image build failed:\n{tail}")
    config = environment.load_config(root)
    raw = environment.export_files(image, config["environment"]["workdir"], [adapter.SOURCE_DIR])
    base = {k: v.decode("utf-8", "replace") for k, v in raw.items()}
    from factory.gates import semantic

    # The recorded semantic mutants (7.5b) are inputs: changing or adding them makes G7 stale.
    prov = prov | {
        "inputs": provenance.input_hashes(evidence, semantic.inputs(evidence / "semantic"))
    }
    extra = semantic.load(evidence / "semantic")
    result = mutation.run(task, adapter, workdir, image, base, extra)
    record = {"provenance": prov} | result
    (evidence / "G7_mutants.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return mutation.judge(result, mutation.new_test_functions(task)) | {"provenance": prov}


def validate(
    root: Path, task: Path, gates: list[str], evidence_root: Path
) -> tuple[list[dict], list[str]]:
    """Run gates, stamping every evidence file with the package and factory it came from.

    Returns the gate results and the evidence files in this task's directory that belong to a
    different package (for example gates not rerun after the package changed); callers must
    treat any such file as a failure, never as evidence for this package.
    """
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    workdir = config["environment"]["workdir"]
    evidence = evidence_root / task.name
    evidence.mkdir(parents=True, exist_ok=True)
    prov = provenance.provenance(task)
    runners = {
        "G1": lambda: g1(task, adapter, workdir),
        "G2": lambda: g2(task, evidence, adapter, workdir, prov),
        "G3": lambda: g3(task, evidence, prov),
        "G4": lambda: g4(task, adapter, workdir, evidence, prov),
        "G5": lambda: g5(task, evidence, adapter, workdir, prov),
        "G6": lambda: g6(task, evidence, prov),
        "G7": lambda: g7(task, evidence, prov, adapter, workdir, root),
    }
    results = []
    for gate in gates:
        result = {"provenance": prov} | runners[gate]()
        (evidence / f"{gate}.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
        results.append(result)
    return results, provenance.stale_evidence(task, evidence)

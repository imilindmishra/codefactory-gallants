"""Gates G1-G3 (PROMPT.md section 5). Each returns {"gate", "pass", "checks"} and the caller
writes it as evidence. Deterministic code decides; nothing here asks a model.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
import tomllib
from pathlib import Path

from factory import environment, harbor
from factory.evidence import trials

# Static scan of feature tests: anything that reaches the network or reads credentials.
NETWORK_OR_SECRET = re.compile(
    r"\b(socket|requests|urllib|http\.client|httpx|aiohttp|smtplib|ftplib)\b"
    r"|https?://"
    r"|\b\w*(API_KEY|TOKEN|SECRET|PASSWORD)\w*\b",
    re.IGNORECASE,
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


def copied_patch_lines(patch: str, instruction: str) -> list[str]:
    added = (line[1:].strip() for line in patch.splitlines() if line.startswith("+"))
    return sorted(
        {
            line
            for line in added
            if not line.startswith("++")
            and len(line) >= MIN_COPIED_LINE
            and CODE_CHARS & set(line)
            and line in instruction
        }
    )


def network_or_secret_uses(feature_dir: Path) -> list[str]:
    hits = []
    for path in sorted(feature_dir.rglob("*.py")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if NETWORK_OR_SECRET.search(line):
                hits.append(f"{path.relative_to(feature_dir)}:{n}: {line.strip()}")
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


def g1(task: Path, adapter, workdir: str) -> dict:
    checks = {"harbor_lint_clean": _check(not (lint := harbor.lint(task)), lint)}
    checks |= static_checks(task)
    # Build the image from the package's own Dockerfile (layers are shared with earlier builds).
    dockerfile = (task / "environment" / "Dockerfile").read_text()
    tag = "factory-g1:" + hashlib.sha256(dockerfile.encode()).hexdigest()[:12]
    rc, tail = environment.build(dockerfile, tag)
    checks["image_builds"] = _check(rc == 0, tail if rc else tag)
    if rc:
        return _result("G1", checks)
    script = (
        f"git apply --check --binary /solution/solution.patch || exit 10; "
        f"git apply --binary /solution/solution.patch; "
        f"tar -xf /tests/pristine_tests.tar -C {workdir} && cp -R /tests/feature/. {workdir}/ && "
        f"{shlex.join(adapter.TEST_CMD)} -c /tests/config/{adapter.TEST_CONFIG} --rootdir {workdir}"
        f" --collect-only -q {workdir}/{adapter.TESTS_DIR}"
    )
    p = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "-w", workdir]
        + ["-v", f"{(task / 'tests').resolve()}:/tests:ro"]
        + ["-v", f"{(task / 'solution').resolve()}:/solution:ro", tag, "bash", "-c", script],
        capture_output=True,
        text=True,
    )
    checks["patch_applies_to_clean_checkout"] = _check(p.returncode != 10, p.stderr[-500:])
    collected = {line for line in p.stdout.splitlines() if "::" in line}
    f2p, p2p = _lists(task)
    not_collected = sorted(set(f2p + p2p) - collected)
    checks["every_listed_test_is_collected"] = _check(
        p.returncode == 0 and not not_collected,
        {"collected": len(collected), "not_collected": not_collected[:50], "exit": p.returncode},
    )
    return _result("G1", checks)


def judge_g2(ev: dict, f2p: list[str], p2p: list[str]) -> dict:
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
        },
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


def g2(task: Path, evidence: Path) -> dict:
    ev = trials.run_and_record(task, "nop", evidence / "G2_nop.json", "G2 nop")
    return judge_g2(ev, *_lists(task))


def g3(task: Path, evidence: Path) -> dict:
    runs = [
        trials.run_and_record(task, "oracle", evidence / f"G3_oracle_{i}.json", f"G3 oracle {i}")
        for i in (1, 2, 3)
    ]
    return judge_g3(runs, *_lists(task))


def validate(root: Path, task: Path, gates: list[str], evidence_root: Path) -> list[dict]:
    config = environment.load_config(root)
    adapter = environment.load_adapter(config)
    evidence = evidence_root / task.name
    evidence.mkdir(parents=True, exist_ok=True)
    runners = {
        "G1": lambda: g1(task, adapter, config["environment"]["workdir"]),
        "G2": lambda: g2(task, evidence),
        "G3": lambda: g3(task, evidence),
    }
    results = []
    for gate in gates:
        result = runners[gate]()
        (evidence / f"{gate}.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
        results.append(result)
    return results

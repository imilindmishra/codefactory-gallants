"""G4 determinism (PROMPT.md section 5): G2 and G3 must hold under random test order and varied
COLUMNS, LANG, TZ and PYTHONHASHSEED, with zero flakes.

Runs happen in a validation image derived from the package's own image plus the repo's
ordering tools (adapter VALIDATION_INSTALL), never the shipped image. Each variant runs the
package's real tests/test.sh, once with no agent patch (nop) and once with the reference patch
(oracle); order and environment reach pytest through the container environment (the verifier
inherits it; an agent cannot set it). One more pair varies the collected set: only the feature
test files are collected. A test whose outcome differs between variants is a flake.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from factory import environment, packager
from factory.evidence import trials

# Each variant: its random-order seed and the environment it runs under.
VARIANTS = (
    {
        "name": "seed-1",
        "seed": 1,
        "env": {"COLUMNS": "80", "LANG": "C.UTF-8", "TZ": "UTC", "PYTHONHASHSEED": "0"},
    },
    {
        "name": "seed-2",
        "seed": 2,
        "env": {"COLUMNS": "40", "LANG": "C", "TZ": "IST-5:30", "PYTHONHASHSEED": "1"},
    },
    {
        "name": "seed-3",
        "seed": 3,
        "env": {
            "COLUMNS": "200",
            "LANG": "en_US.UTF-8",
            "TZ": "EST+5",
            "PYTHONHASHSEED": "4294967295",
        },
    },
)


def validation_image(task: Path, adapter) -> str:
    """The package's own image plus the ordering tools; built once per Dockerfile content."""
    dockerfile = (task / "environment" / "Dockerfile").read_text()
    base = "factory-gate:" + hashlib.sha256(dockerfile.encode()).hexdigest()[:12]
    for tag, text in ((base, dockerfile),):
        if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode:
            rc, tail = environment.build(text, tag)
            if rc:
                raise RuntimeError(f"building {tag} failed:\n{tail}")
    derived = f"FROM {base}\n" + "".join(f"RUN {c}\n" for c in adapter.VALIDATION_INSTALL)
    tag = "factory-gate-validate:" + hashlib.sha256(derived.encode()).hexdigest()[:12]
    if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode:
        rc, tail = environment.build(derived, tag)
        if rc:
            raise RuntimeError(f"building {tag} failed:\n{tail}")
    return tag


def _run_test_sh(image: str, task: Path, patch: str, env: dict[str, str]) -> dict:
    """The package's test.sh in a fresh container, as Harbor's verifier would run it."""
    owner = f"{os.getuid()}:{os.getgid()}"
    with tempfile.TemporaryDirectory() as tmp:
        tests, logs = Path(tmp) / "tests", Path(tmp) / "logs"
        shutil.copytree(task / "tests", tests)
        (logs / "artifacts").mkdir(parents=True)
        (logs / "verifier").mkdir()
        (logs / "verifier").chmod(0o777)
        (logs / "artifacts" / "agent.patch").write_text(patch)
        cmd = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "-v",
            f"{tests}:/tests",
            "-v",
            f"{logs}:/logs",
        ]
        for key, value in env.items():
            cmd += ["-e", f"{key}={value}"]
        script = f"bash /tests/test.sh; chmod -R u+rwX /tests; chown -R {owner} /tests /logs"
        subprocess.run([*cmd, image, "bash", "-c", script], capture_output=True, text=True)
        reward = logs / "verifier" / "reward.txt"
        junit = logs / "verifier" / "junit.xml"
        return {
            "reward": float(reward.read_text()) if reward.exists() else None,
            "junit": junit.read_text() if junit.exists() else None,
        }


def _run_feature_files(
    image: str, task: Path, adapter, workdir: str, patch: str, files: list[str]
) -> dict:
    """Only the feature test files collected (as the verifier's user), without or with the
    patch: the collection-variation run."""
    uid = packager.RUN_UID
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        out.mkdir()
        out.chmod(0o777)
        (Path(tmp) / "agent.patch").write_text(patch)
        apply = "git apply --binary /work/agent.patch && " if patch else ""
        script = (
            f"{apply}cp -R /tests/feature/. {workdir}/ && setpriv --reuid={uid} --regid={uid}"
            f" --clear-groups -- env HOME=/tmp {shlex.join(adapter.TEST_CMD)}"
            f" -c /tests/config/{adapter.TEST_CONFIG} --rootdir {workdir}"
            f" --junitxml=/out/junit.xml {shlex.join(files)} > /dev/null 2>&1; chmod a+r /out/*"
        )
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "-w",
                workdir,
                "-v",
                f"{(task / 'tests').resolve()}:/tests:ro",
                "-v",
                f"{tmp}:/work:ro",
                "-v",
                f"{out}:/out",
                image,
                "bash",
                "-c",
                script,
            ],
            capture_output=True,
            text=True,
        )
        junit = out / "junit.xml"
        return {"reward": None, "junit": junit.read_text() if junit.exists() else None}


def _outcomes(junit: str | None, ids: list[str]) -> dict[str, str]:
    if junit is None:
        return dict.fromkeys(ids, "missing")
    records, _ = trials.classify(junit, ids)
    return {n: r["outcome"] for n, r in records.items()}


def run(task: Path, adapter, workdir: str) -> list[dict]:
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task / "tests" / "pass_to_pass.json").read_text())
    image = validation_image(task, adapter)
    patch = (task / "solution" / "solution.patch").read_text()
    runs = []
    for variant in VARIANTS:
        order = " ".join(a.format(seed=variant["seed"]) for a in adapter.RANDOM_ORDER_ARGS)
        env = {**variant["env"], "PYTEST_ADDOPTS": order}
        for agent, agent_patch in (("nop", ""), ("oracle", patch)):
            result = _run_test_sh(image, task, agent_patch, env)
            runs.append(
                {
                    "variant": variant["name"],
                    "agent": agent,
                    "env": env,
                    "reward": result["reward"],
                    "tests": _outcomes(result["junit"], f2p + p2p),
                }
            )
    feature_files = sorted({n.split("::", 1)[0] for n in f2p})
    for agent, agent_patch in (("nop", ""), ("oracle", patch)):
        result = _run_feature_files(image, task, adapter, workdir, agent_patch, feature_files)
        runs.append(
            {
                "variant": "feature-files-only",
                "agent": agent,
                "env": {},
                "reward": None,
                "tests": _outcomes(result["junit"], f2p),
            }
        )
    return runs


def judge(runs: list[dict], f2p: list[str], p2p: list[str]) -> dict:
    """G2 and G3 must hold in every variant, and no test may change outcome between them."""

    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    bad_nop, bad_oracle, flakes = [], [], {}
    for run in runs:
        tests = run["tests"]
        if run["agent"] == "nop":
            wrong = [n for n in f2p if tests.get(n) != "failed"]
            wrong += [n for n in p2p if n in tests and tests[n] != "passed"]
            if wrong or (run["reward"] is not None and run["reward"] != 0.0):
                bad_nop.append(
                    {"variant": run["variant"], "reward": run["reward"], "tests": wrong[:20]}
                )
        else:
            wrong = [n for n, outcome in tests.items() if outcome != "passed"]
            if wrong or (run["reward"] is not None and run["reward"] != 1.0):
                bad_oracle.append(
                    {"variant": run["variant"], "reward": run["reward"], "tests": wrong[:20]}
                )
    for agent in ("nop", "oracle"):
        seen: dict[str, set[str]] = {}
        for run in (r for r in runs if r["agent"] == agent):
            for nodeid, outcome in run["tests"].items():
                seen.setdefault(nodeid, set()).add(outcome)
        flakes |= {f"{agent}: {n}": sorted(o) for n, o in seen.items() if len(o) > 1}
    variants = sorted({r["variant"] for r in runs})
    checks = {
        "variants_ran": check(len(variants) == len(VARIANTS) + 1, variants),
        "g2_holds_in_every_variant": check(not bad_nop, bad_nop),
        "g3_holds_in_every_variant": check(not bad_oracle, bad_oracle),
        "zero_flakes": check(not flakes, dict(list(flakes.items())[:20])),
    }
    return {"gate": "G4", "pass": all(c["pass"] for c in checks.values()), "checks": checks}

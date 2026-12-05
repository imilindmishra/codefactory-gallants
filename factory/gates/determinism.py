"""G4 determinism (PROMPT.md section 5): G2 and G3 must hold under random test order and varied
COLUMNS, LANG, TZ and PYTHONHASHSEED, with zero flakes.

Runs happen in a validation image derived from the package's own image plus the repo's
ordering tools (adapter VALIDATION_INSTALL), never the shipped image. Each variant runs the
package's real tests/test.sh, once with no agent patch (nop) and once with the reference patch
(oracle); order and environment reach pytest through the container environment (the verifier
inherits it; an agent cannot set it). One more pair varies the collected set: only the feature
test files are collected. A test whose outcome differs between variants is a flake.

Every nop run is judged as G2 judges its run (each feature test fails in its body for an
accepted reason, no collection errors, reward 0 and equal to the reward recomputed from JUnit),
every oracle run as G3. A pytest plugin (gates/g4_effects.py, validation image only) records
from inside each real test run what the variant changed, normalised to its effect (text
encoding, time zone, terminal width, str hash): a knob with fewer distinct effects than
variants fails the gate. Node runners get the same from gates/g4_effects.cjs (plan 9.3), with
the adapter's own knobs (G4_VARIANT_ENV) and order flags (testrun.order_env).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from factory import environment, packager, testrun
from factory import reward as reward_mod
from factory.evidence import trials

RUN_TIMEOUT = 900
KILLED = 124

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
        "env": {
            "COLUMNS": "40",
            "LANG": "en_US.ISO-8859-15",  # Latin-9; LANG=C would still be UTF-8 in Python 3.12
            "TZ": "IST-5:30",
            "PYTHONHASHSEED": "1",
        },
    },
    {
        "name": "seed-3",
        "seed": 3,
        "env": {
            "COLUMNS": "200",
            "LANG": "en_US.ISO-8859-1",  # Latin-1 (both from environment.VARIANT_LOCALES)
            "TZ": "EST+5",
            "PYTHONHASHSEED": "4294967295",
        },
    },
)


def variants(adapter) -> tuple[dict, ...]:
    """VARIANTS with the adapter's own environment per variant (G4_VARIANT_ENV), for runtimes
    where a Python knob has no effect: the knobs judged are that environment's keys."""
    envs = getattr(adapter, "G4_VARIANT_ENV", None)
    if envs is None:
        return VARIANTS
    return tuple({**v, "env": dict(env)} for v, env in zip(VARIANTS, envs, strict=True))


def validation_image(task: Path, adapter) -> str:
    """The package's own image plus the ordering tools; built once per Dockerfile content."""
    dockerfile = (task / "environment" / "Dockerfile").read_text()
    base = "factory-gate:" + hashlib.sha256(dockerfile.encode()).hexdigest()[:12]
    for tag, text in ((base, dockerfile),):
        if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode:
            rc, tail = environment.build(text, tag)
            if rc:
                raise RuntimeError(f"building {tag} failed:\n{tail}")
    derived = f"FROM {base}\n" + environment.validation_steps(adapter)
    tag = "factory-gate-validate:" + hashlib.sha256(derived.encode()).hexdigest()[:12]
    if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode:
        rc, tail = environment.build(derived, tag)
        if rc:
            raise RuntimeError(f"building {tag} failed:\n{tail}")
    return tag


def _run_test_sh(image: str, task: Path, patch: str, env: dict[str, str]) -> dict:
    """The package's test.sh in a fresh container, as Harbor's verifier would run it."""
    owner = f"{os.getuid()}:{os.getgid()}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tests, logs = Path(tmp) / "tests", Path(tmp) / "logs"
        shutil.copytree(task / "tests", tests)
        (logs / "artifacts").mkdir(parents=True)
        (logs / "verifier").mkdir()
        (logs / "verifier").chmod(0o777)
        (logs / "artifacts" / "agent.patch").write_text(patch)
        cmd = [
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
        p = environment.docker_run([*cmd, image, "bash", "-c", script], timeout=RUN_TIMEOUT)
        if p.returncode == KILLED:
            return {"reward": None, "junit": None, "effects": None}
        junit = logs / "verifier" / "junit.xml"
        effects = logs / "verifier" / Path(EFFECTS_FILE).name
        return {
            "reward": harbor_reward(logs / "verifier"),
            "junit": junit.read_text() if junit.exists() else None,
            "effects": json.loads(effects.read_text()) if effects.exists() else None,
        }


def harbor_reward(verifier: Path) -> float | None:
    reward_json, reward_txt = verifier / "reward.json", verifier / "reward.txt"
    try:
        if reward_json.exists():
            rewards = json.loads(reward_json.read_text())
            numeric = isinstance(rewards, dict) and all(
                isinstance(v, int | float) and math.isfinite(v) for v in rewards.values()
            )
            return float(rewards["reward"]) if numeric and "reward" in rewards else None
        if reward_txt.exists():
            value = float(reward_txt.read_text())
            return value if math.isfinite(value) else None
    except (OSError, ValueError, OverflowError):
        return None
    return None


def _run_feature_files(
    image: str, task: Path, adapter, workdir: str, patch: str, files: list[str]
) -> dict:
    """Only the feature test files collected (as the verifier's user), without or with the
    patch: the collection-variation run."""
    uid = packager.RUN_UID
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        out = Path(tmp) / "out"
        out.mkdir()
        out.chmod(0o777)
        (Path(tmp) / "agent.patch").write_text(patch)
        apply = "git apply --binary /work/agent.patch && " if patch else ""
        run_args = testrun.run_args(
            adapter, "/out/junit.xml", files, f"/tests/config/{adapter.TEST_CONFIG}", workdir
        )
        script = (
            f"{apply}cp -R /tests/feature/. {workdir}/ && setpriv --reuid={uid} --regid={uid}"
            f" --clear-groups -- env HOME=/tmp {shlex.join([*adapter.TEST_CMD, *run_args])}"
            " > /dev/null 2>&1; chmod a+r /out/*"
        )
        p = environment.docker_run(
            [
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
            timeout=RUN_TIMEOUT,
        )
        junit = out / "junit.xml"
        found = junit.exists() and p.returncode != KILLED
        return {"reward": None, "junit": junit.read_text() if found else None}


def _records(junit: str | None, f2p: list[str], p2p: list[str]) -> dict:
    """Every listed test's record (outcome, failure kind), the modules that failed to collect,
    and the reward recomputed from the JUnit report."""
    if junit is None:
        return {
            "tests": {n: {"outcome": "missing"} for n in f2p + p2p},
            "collection_errors": [],
            "reward_recomputed": None,
        }
    records, broken = trials.classify(junit, f2p + p2p)
    return {
        "tests": records,
        "collection_errors": broken,
        "reward_recomputed": reward_mod.reward(reward_mod.passed_keys(junit), f2p, p2p),
    }


def _outcomes(junit: str | None, ids: list[str]) -> dict[str, str]:
    """Just each test's outcome (mutation runs need no more)."""
    return {n: r["outcome"] for n, r in _records(junit, ids, [])["tests"].items()}


# The effects recorder (gates/g4_effects.py or .cjs, in the validation image) writes here from
# inside the run.
EFFECTS_FILE = "/logs/verifier/g4_effects.json"


def run(task: Path, adapter, workdir: str) -> tuple[list[dict], dict[str, dict]]:
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task / "tests" / "pass_to_pass.json").read_text())
    image = validation_image(task, adapter)
    patch = (task / "solution" / "solution.patch").read_text()
    runs, observed = [], {}
    for variant in variants(adapter):
        env = {
            **variant["env"],
            **testrun.order_env(adapter, variant["seed"]),
            "FACTORY_G4_EFFECTS": EFFECTS_FILE,
        }
        for agent, agent_patch in (("nop", ""), ("oracle", patch)):
            result = _run_test_sh(image, task, agent_patch, env)
            runs.append(
                {
                    "variant": variant["name"],
                    "agent": agent,
                    "env": env,
                    "reward": result["reward"],
                    "effects": result["effects"],
                    **_records(result["junit"], f2p, p2p),
                }
            )
            # What the test process itself saw; nop and oracle must agree (same environment).
            seen = observed.setdefault(variant["name"], result["effects"])
            if seen != result["effects"]:
                observed[variant["name"]] = {"error": f"nop saw {seen}, oracle {result['effects']}"}
            if result["effects"] is None:
                observed[variant["name"]] = {"error": "the test run wrote no effects file"}
    feature_files = sorted({n.split("::", 1)[0] for n in f2p})
    for agent, agent_patch in (("nop", ""), ("oracle", patch)):
        result = _run_feature_files(image, task, adapter, workdir, agent_patch, feature_files)
        runs.append(
            {
                "variant": "feature-files-only",
                "agent": agent,
                "env": {},
                "reward": None,
                **_records(result["junit"], f2p, []),
            }
        )
    return runs, observed


def _outcome(record) -> str:
    return record["outcome"] if isinstance(record, dict) else record


def _bad_run(run: dict, f2p: list[str], p2p: list[str]) -> list[str]:
    """Why one run breaks G2 (nop) or G3 (oracle); empty when it holds."""
    tests, problems = run["tests"], []
    if run.get("collection_errors"):
        problems.append(f"collection errors: {run['collection_errors']}")
    if run["agent"] == "nop":
        for n in f2p:
            record = tests.get(n) or {"outcome": "missing"}
            if _outcome(record) != "failed":
                problems.append(f"{n}: {_outcome(record)}, not failed")
            elif trials.failure_label(record) not in trials.ACCEPTED_NOP_FAILURES:
                problems.append(f"{n}: fails for {trials.failure_label(record)}")
        problems += [f"{n}: {_outcome(tests[n])}" for n in p2p if n in tests
                     and _outcome(tests[n]) != "passed"]  # fmt: skip
        expected = 0.0
    else:
        problems += [f"{n}: {_outcome(r)}" for n, r in tests.items() if _outcome(r) != "passed"]
        expected = 1.0
    if run["reward"] is not None:
        if run["reward"] != expected:
            problems.append(f"reward {run['reward']}")
        if run.get("reward_recomputed") != run["reward"]:
            problems.append(f"reward {run['reward']} != JUnit {run.get('reward_recomputed')}")
    return problems[:20]


def ineffective(observed: dict[str, dict] | None, variants: tuple[dict, ...] = VARIANTS) -> dict:
    """Knobs whose variants did not produce as many distinct observed values as requested."""
    names = {v["name"] for v in variants}
    if not observed or set(observed) != names:
        return {"missing": sorted(names - set(observed or {}))}
    errors = {name: o["error"] for name, o in observed.items() if "error" in o}
    if errors:
        return {"errors": errors}
    out = {}
    for knob in variants[0]["env"]:
        asked = {v["env"][knob] for v in variants}
        seen = {json.dumps(observed[v["name"]].get(knob)) for v in variants}
        if len(seen) < len(asked):
            out[knob] = {v["name"]: observed[v["name"]].get(knob) for v in variants}
    return out


def judge(
    runs: list[dict],
    f2p: list[str],
    p2p: list[str],
    observed: dict[str, dict] | None = None,
    variants: tuple[dict, ...] = VARIANTS,
) -> dict:
    """G2 and G3 must hold in every variant, each variant must take effect, and no test may
    change outcome between variants. variants: what run() ran (variants(adapter))."""

    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    bad = {"nop": [], "oracle": []}
    for run in runs:
        problems = _bad_run(run, f2p, p2p)
        if problems:
            bad[run["agent"]].append({"variant": run["variant"], "problems": problems})
    flakes = {}
    for agent in ("nop", "oracle"):
        seen: dict[str, set[str]] = {}
        for run in (r for r in runs if r["agent"] == agent):
            for nodeid, record in run["tests"].items():
                seen.setdefault(nodeid, set()).add(_outcome(record))
        flakes |= {f"{agent}: {n}": sorted(o) for n, o in seen.items() if len(o) > 1}
    ran = sorted({r["variant"] for r in runs})
    no_effect = ineffective(observed, variants)
    checks = {
        "variants_ran": check(len(ran) == len(variants) + 1, ran),
        "every_variant_takes_effect": check(not no_effect, no_effect),
        "g2_holds_in_every_variant": check(not bad["nop"], bad["nop"]),
        "g3_holds_in_every_variant": check(not bad["oracle"], bad["oracle"]),
        "zero_flakes": check(not flakes, dict(list(flakes.items())[:20])),
    }
    return {"gate": "G4", "pass": all(c["pass"] for c in checks.values()), "checks": checks}

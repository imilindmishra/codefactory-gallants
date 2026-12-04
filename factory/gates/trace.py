"""G5 trace (PROMPT.md section 5): every test carries an R-id; every requirement has a test; tags
match observed behaviour; at least one real NEW requirement.

The feature tests' R-ids come from their names (`test_r<n>_...`; for runners that name tests
in prose, such as vitest, `r<n> ...` in the last ` > ` segment), the requirements from the
package's instruction.md. Behaviour is what G2 and G3 observed, read from their evidence for
this exact package (never re-run, never assumed):
  without the patch  fail_to_pass tests run alone (G2_alone.json); feature tests in
                     pass_to_pass from the nop trial (G2_nop.json)
  with the patch     every feature test in all three oracle trials (G3_oracle_1..3.json,
                     all required)
Every test the runner collects from the feature files (in the package image, so a test left out of
both lists is seen too) must be in a list and carry an R-id; a collection error fails G5.
NEW and CHANGED tests must fail without the patch and pass with it; PRESERVED tests must pass
both ways. A NEW requirement is "real" when it has such a test.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from pathlib import Path

from factory import packager, testrun
from factory.evidence import provenance
from factory.stages import spec

_TEST = re.compile(r"^(?:test_r(\d+)_|r(\d+) )")


def requirement_of(nodeid: str) -> str | None:
    name = nodeid.split("::")[-1].split("[")[0].split(" > ")[-1]
    match = _TEST.match(name)
    return f"R{match[1] or match[2]}" if match else None


ORACLE_RUNS = 3


# The G2/G3 evidence G5 judges from; hashed into G5's provenance, so a later G2/G3 rerun makes
# G5 stale.
INPUTS = ["G2_alone.json", "G2_nop.json"] + [
    f"G3_oracle_{i}.json" for i in range(1, ORACLE_RUNS + 1)
]


MARK = "@@factory-g5-collection@@"


def collect_feature_tests(task: Path, adapter, workdir: str, image: str) -> dict:
    """What the feature files add to the graded collection, as the tests' user in the package
    image, on the tree test.sh grades: pristine tests plus the reference patch.

    Collected three ways and joined: the whole tests dir without the feature files (base) and
    with them (anything they add: tests that exist only once the patch is applied, items a
    feature conftest makes), plus the feature test files named explicitly (tests under file names
    the config does not collect). Full node IDs; a collection error is returned, never raised."""
    files = feature_files(task)
    uid = packager.RUN_UID
    config = f"/tests/config/{adapter.TEST_CONFIG}"

    def collect(targets: list[str]) -> str:
        cmd = testrun.collect_cmd(adapter, targets, config, workdir)
        as_runner = f"setpriv --reuid={uid} --regid={uid} --clear-groups -- env HOME=/tmp"
        return f"{as_runner} {shlex.join(cmd)}"

    script = (
        f"tar -xf /tests/pristine_tests.tar -C {workdir}"
        " && git apply --binary /solution/solution.patch || exit 3;"
        f" {collect([adapter.TESTS_DIR])}; rc=$?; echo; echo {MARK} $rc;"
        f" cp -R /tests/feature/. {workdir}/ || exit 4;"
        f" {collect([adapter.TESTS_DIR])}; rc=$?; echo; echo {MARK} $rc;"
        + (f" {collect(files)}; rc=$?; echo; echo {MARK} $rc" if files else f" echo {MARK} 5")
    )
    p = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "-w", workdir]
        + ["-v", f"{(task / 'tests').resolve()}:/tests:ro"]
        + ["-v", f"{(task / 'solution').resolve()}:/solution:ro", image, "bash", "-c", script],
        capture_output=True,
        text=True,
        errors="replace",
    )
    parts, codes, current = [], [], []
    for line in p.stdout.splitlines():
        if line.startswith(MARK):
            parts.append(testrun.parse_collected(adapter, "\n".join(current), workdir))
            codes.append(int(line.split()[-1]))
            current = []
        else:
            current.append(line)
    if p.returncode or len(parts) != 3:
        return {"ids": [], "error": f"exit {p.returncode}: {(p.stderr or p.stdout)[-1500:]}"}
    # pytest exit 5: nothing collected; anything else non-zero is a collection problem.
    bad = [c for c in codes if c not in (0, 5)]
    base, with_feature, named = parts
    added = [n for n in with_feature if n not in set(base)]
    ids = added + [n for n in named if n not in set(added)]
    # Feature files must only add: a base item that vanishes means they changed collection.
    removed = [n for n in base if n not in set(with_feature)]
    error = f"collection exit codes {codes}: {p.stdout[-1500:]}" if bad else None
    return {"ids": ids, "error": error, "removed": removed}


def feature_files(task: Path) -> list[str]:
    """The package's feature test modules (relative paths), by the runner's test-file suffix,
    which the packager enforces; hook modules are not test modules."""
    feature = task / "tests" / "feature"
    return sorted(
        p.relative_to(feature).as_posix()
        for p in feature.rglob("*")
        if p.is_file()
        and p.name not in ("conftest.py", "__init__.py")
        and "__pycache__" not in p.parts
    )


def unlisted(collected: list[str], listed: list[str]) -> dict[str, list[str]]:
    """Collected feature tests that no list runs, and collected ones without an R-id."""
    in_lists = set(listed)
    return {
        "not_in_any_list": [n for n in collected if n not in in_lists],
        "no_r_id": [n for n in collected if requirement_of(n) is None],
    }


def observed(evidence: Path, f2p: list[str], p2p_feature: list[str]) -> tuple[dict, dict]:
    """Outcome per feature test without the patch and with it, from G2/G3 evidence."""
    alone = json.loads((evidence / "G2_alone.json").read_text())["tests"]
    nop = json.loads((evidence / "G2_nop.json").read_text())
    without = {n: alone[n]["nop"]["outcome"] for n in f2p if n in alone}
    nop_bad = nop.get("pass_to_pass_not_passed", {})
    without |= {n: nop_bad[n]["outcome"] if n in nop_bad else "passed" for n in p2p_feature}
    with_patch: dict[str, str] = {}
    for path in sorted(evidence.glob("G3_oracle_*.json")):
        run = json.loads(path.read_text())
        records = run.get("fail_to_pass", {})
        bad = run.get("pass_to_pass_not_passed", {})
        for n in f2p:
            outcome = records.get(n, {}).get("outcome", "missing")
            if with_patch.get(n, "passed") == "passed":
                with_patch[n] = outcome
        for n in p2p_feature:
            outcome = bad[n]["outcome"] if n in bad else "passed"
            if with_patch.get(n, "passed") == "passed":
                with_patch[n] = outcome
    return without, with_patch


def judge(
    requirements: list[dict], tests: list[str], without: dict[str, str], with_patch: dict[str, str]
) -> dict:
    def check(passed: bool, detail) -> dict:
        return {"pass": bool(passed), "detail": detail}

    tags = {r["id"]: r["tag"] for r in requirements}
    untagged = [t for t in tests if requirement_of(t) is None]
    unknown = [t for t in tests if requirement_of(t) not in (None, *tags)]
    by_req: dict[str, list[str]] = {}
    for t in tests:
        if (rid := requirement_of(t)) in tags:
            by_req.setdefault(rid, []).append(t)
    uncovered = sorted(set(tags) - set(by_req), key=lambda r: int(r[1:]))
    mismatched, real_new = {}, []
    for rid, members in by_req.items():
        for t in members:
            before, after = without.get(t, "missing"), with_patch.get(t, "missing")
            if tags[rid] == "PRESERVED":
                ok = before == "passed" and after == "passed"
                expect = "passes without and with the patch"
            else:
                ok = before == "failed" and after == "passed"
                expect = "fails without the patch, passes with it"
            if not ok:
                mismatched[t] = {
                    "requirement": rid,
                    "tag": tags[rid],
                    "expected": expect,
                    "without_patch": before,
                    "with_patch": after,
                }
            elif tags[rid] == "NEW":
                real_new.append(rid)
    checks = {
        "every_test_carries_an_r_id": check(
            not untagged and not unknown, {"untagged": untagged, "unknown": unknown}
        ),
        "every_requirement_has_a_test": check(not uncovered, uncovered),
        "tags_match_observed_behaviour": check(not mismatched, mismatched),
        "at_least_one_real_new_requirement": check(bool(real_new), sorted(set(real_new))),
    }
    return {"gate": "G5", "pass": all(c["pass"] for c in checks.values()), "checks": checks}


def g5(task: Path, evidence: Path, collected: dict | None) -> dict:
    """collected: collect_feature_tests() for this package (None: not collected, which fails)."""
    needed = INPUTS
    missing = [n for n in needed if not (evidence / n).exists()]
    stale = [n for n in provenance.stale_evidence(task, evidence) if n.startswith(("G2", "G3"))]
    if missing or stale:
        return {
            "gate": "G5",
            "pass": False,
            "checks": {
                "g2_g3_evidence_for_this_package": {
                    "pass": False,
                    "detail": {
                        "missing": missing,
                        "stale": stale,
                        "fix": "run G2 and G3 on this package first",
                    },
                }
            },
        }
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((task / "tests" / "pass_to_pass.json").read_text())
    files = set(feature_files(task))
    p2p_feature = [n for n in p2p if n.split("::", 1)[0] in files]
    requirements = spec.parse_requirements((task / "instruction.md").read_text())
    without, with_patch = observed(evidence, f2p, p2p_feature)
    result = judge(requirements, f2p + p2p_feature, without, with_patch)
    feature_dir = task / "tests" / "feature"
    hooks = [
        problem
        for path in sorted(feature_dir.rglob("*.py"))
        for problem in packager.hook_problems(
            path.relative_to(feature_dir).as_posix(), path.read_text()
        )
    ]
    if collected is None or collected["error"]:
        stray = {"collection_error": None if collected is None else collected["error"]}
        ok = False
    else:
        stray = unlisted(collected["ids"], f2p + p2p_feature) | {
            "base_items_removed": collected.get("removed", [])[:20],
            "plugin_or_hook_code": hooks,
        }
        ok = bool(collected["ids"]) and not any(stray.values())
    result["checks"]["every_collected_feature_test_is_listed_and_tagged"] = {
        "pass": ok,
        "detail": stray,
    }
    result["pass"] = all(c["pass"] for c in result["checks"].values())
    return result

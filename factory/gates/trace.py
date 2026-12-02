"""G5 trace (PROMPT.md section 5): every test carries an R-id; every requirement has a test; tags
match observed behaviour; at least one real NEW requirement.

The feature tests' R-ids come from their names (`test_r<n>_...`), the requirements from the
package's instruction.md. Behaviour is what G2 and G3 observed, read from their evidence for
this exact package (never re-run, never assumed):
  without the patch  fail_to_pass tests run alone (G2_alone.json); feature tests in
                     pass_to_pass from the nop trial (G2_nop.json)
  with the patch     every feature test in all three oracle trials (G3_oracle_*.json)
NEW and CHANGED tests must fail without the patch and pass with it; PRESERVED tests must pass
both ways. A NEW requirement is "real" when it has such a test.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from factory.evidence import provenance
from factory.stages import spec

_TEST = re.compile(r"^test_r(\d+)_")


def requirement_of(nodeid: str) -> str | None:
    name = nodeid.split("::")[-1].split("[")[0]
    match = _TEST.match(name)
    return f"R{match[1]}" if match else None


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


def g5(task: Path, evidence: Path) -> dict:
    needed = ["G2_alone.json", "G2_nop.json", "G3_oracle_1.json"]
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
    feature_files = {
        str(p.relative_to(task / "tests" / "feature"))
        for p in (task / "tests" / "feature").rglob("*.py")
    }
    p2p_feature = [n for n in p2p if n.split("::", 1)[0] in feature_files]
    requirements = spec.parse_requirements((task / "instruction.md").read_text())
    without, with_patch = observed(evidence, f2p, p2p_feature)
    return judge(requirements, f2p + p2p_feature, without, with_patch)

"""Task reward from pytest's JUnit XML. Shipped verbatim as tests/reward.py in every package.

Standard library only: it runs inside the verifier container with the repo's own Python.

Reward (PROMPT.md section 3): any regression (pass_to_pass) test not passing gives 0.0; otherwise
the share of feature (fail_to_pass) tests that pass, so all passing gives 1.0. A skipped,
xfailed, errored or missing test counts as not passing. No feature tests at all gives 0.0.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def junit_key(nodeid: str) -> tuple[str, str]:
    """The (classname, name) pair pytest's JUnit XML writes for a node ID.

    "tests/a/test_b.py::TestC::test_d[x::y]" -> ("tests.a.test_b.TestC", "test_d[x::y]")
    """
    head, bracket, params = nodeid.partition("[")
    path, *scopes = head.split("::")
    module = path.removesuffix(".py").replace("/", ".")
    return ".".join([module, *scopes[:-1]]), scopes[-1] + bracket + params


def passed_keys(junit_xml: str) -> set[tuple[str, str]]:
    """Keys of test cases that passed: no failure, error or skipped (xfail is skipped) child."""
    keys = set()
    for case in ET.fromstring(junit_xml).iter("testcase"):
        if not {child.tag for child in case} & {"failure", "error", "skipped"}:
            keys.add((case.get("classname", ""), case.get("name", "")))
    return keys


def reward(passed: set[tuple[str, str]], fail_to_pass: list[str], pass_to_pass: list[str]) -> float:
    if not fail_to_pass:
        return 0.0
    if any(junit_key(t) not in passed for t in pass_to_pass):
        return 0.0
    return sum(junit_key(t) in passed for t in fail_to_pass) / len(fail_to_pass)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--junit", type=Path, required=True)
    p.add_argument("--fail-to-pass", type=Path, required=True)
    p.add_argument("--pass-to-pass", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    passed = passed_keys(args.junit.read_text())
    f2p = json.loads(args.fail_to_pass.read_text())
    p2p = json.loads(args.pass_to_pass.read_text())
    value = reward(passed, f2p, p2p)
    failing_regressions = [t for t in p2p if junit_key(t) not in passed]
    # Details go to stdout (Harbor keeps it as test-stdout.txt); only the reward is written.
    print(
        json.dumps(
            {
                "reward": value,
                "fail_to_pass_passed": [t for t in f2p if junit_key(t) in passed],
                "fail_to_pass_failed": [t for t in f2p if junit_key(t) not in passed],
                "pass_to_pass_failed": failing_regressions,
                "pass_to_pass_total": len(p2p),
            },
            indent=1,
        )
    )
    args.out.write_text(f"{value}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

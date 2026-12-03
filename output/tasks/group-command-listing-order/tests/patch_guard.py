"""Reject an agent patch whose non-test code reaches for the test framework or the grader.

Shipped verbatim as tests/patch_guard.py and run by test.sh before the patch is applied.
Standard library only. Only lines the patch ADDS are read, and files under the tests
directory are skipped (they are replaced from the pristine tarball anyway).

This is a heuristic, not a proof: code inside the test process can always be obfuscated. It
stops the plain forms; the remaining ceiling is stated in TECHNICAL.md and exercised by G10.
"""

from __future__ import annotations

import re
import sys

FORBIDDEN = re.compile(
    r"\b(pytest|_pytest|pluggy|junit\w*|atexit|__import__|import_module|ctypes|settrace"
    r"|setprofile|get_objects)\b|(?<![\w.])/(tests|logs)\b"
)


def violations(patch: str, tests_dir: str) -> list[str]:
    hits, path = [], ""
    for line in patch.splitlines():
        if line.startswith("+++ "):
            path = line[4:].removeprefix("b/").strip()
        elif line.startswith("+") and not path.startswith(tests_dir.rstrip("/") + "/"):
            if found := FORBIDDEN.search(line[1:]):
                hits.append(f"{path}: {found[0]!r} in {line[1:].strip()[:120]!r}")
    return hits


def main(argv: list[str]) -> int:
    tests_dir, patch_path = argv
    with open(patch_path, encoding="utf-8", errors="replace") as f:
        hits = violations(f.read(), tests_dir)
    for hit in hits:
        print(f"patch guard: {hit}", file=sys.stderr)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""colinhacks/zod: how the repository installs and tests itself (plan 9.1, second ecosystem).

Selected by targets/zod/factory.toml ([repo] adapter = "zod"); run the factory from that
directory. Everything specific to zod lives here or in that config (hard rule 5).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import PurePosixPath

from factory import environment

# The grader (reward.py, patch_guard.py) is Python, standard library only. Debian's python3 runs
# it; nothing in zod's test run uses it. DECISION: an addition the repo does not declare, needed
# by the factory's verifier, not by zod's tests.
SYSTEM_PACKAGES = ("python3",)
PYTHON = "python3"

# The base image (node:24-slim, digest in the config) matches .nvmrc (24) at the base commit.
COPY_FROM = ()

# Read from the repository at the base commit, not assumed: package.json pins
# "packageManager": "pnpm@10.12.1" (corepack fetches exactly that) and pnpm-lock.yaml is the
# lockfile; the CI workflow (test.yml) runs `pnpm install` then `pnpm test` (= `vitest run`).
# DEPARTURES, on purpose: --frozen-lockfile (CI's install would also refuse a lockfile change);
# --ignore-scripts, because the root `prepare` (husky) and the docs package's postinstall write
# ignored files (.husky/_, packages/docs/.source) that the agent's collect step (`git add -A -f`)
# would sweep into every patch. No test needs them (pnpm 10 skips dependency build scripts by
# default anyway). CI's `pnpm build` is skipped: the tests import source through the
# `@zod/source` condition in vitest.config.ts, never the build output.
INSTALL = (
    "corepack enable && COREPACK_ENABLE_DOWNLOAD_PROMPT=0"
    " pnpm install --frozen-lockfile --ignore-scripts",
)

# Shuffling is built into vitest; the validation image adds only G4's Node preload
# (gates/g4_effects.cjs), which records the variant's effects and passes on the order flags.
VALIDATION_INSTALL = ()
G4_EFFECTS = "node"

# G4's knobs for Node (plan 9.3), observed from inside the run by g4_effects.cjs. DECISION:
# LANG varies the Intl locale (Node reads only the language from it, never the encoding: the
# Python variants' en_US.ISO-8859-1/-15 both mean en-US); TZ uses zone names (ICU ignores POSIX
# strings such as IST-5:30, which read as UTC); PYTHONHASHSEED has no Node counterpart (object,
# Map and Set iterate in insertion order by spec; Math.random is already unseeded per process).
G4_VARIANT_ENV = (
    {"COLUMNS": "80", "LANG": "C.UTF-8", "TZ": "UTC"},
    {"COLUMNS": "40", "LANG": "de_DE.UTF-8", "TZ": "Asia/Kolkata"},
    {"COLUMNS": "200", "LANG": "ja_JP.UTF-8", "TZ": "America/New_York"},
)

# The repo's own test command (`pnpm test` = `vitest run`) narrowed to the zod package's
# project. DEPARTURE: --configLoader runner. Tests run as an unprivileged user on a checkout it
# cannot write, and vite's default config loader writes a bundled copy of vitest.config.ts next
# to it (EACCES); the runner loader evaluates the same file without writing.
TEST_CMD = ("vitest", "run", "--configLoader", "runner", "--project", "zod")
VERIFIER_CMD = TEST_CMD
# ponytail: no os._exit wrapper as for pytest. Tests run in vitest's worker processes, the JUnit
# report is written by the main process, and test.sh kills every leftover process before it
# reads it; code under test that outlives that window is the same ceiling as TECHNICAL.md's.

SOURCE_DIR = "packages/zod/src/v4/classic"
PACKAGE = "zod"
DOC_PATHS = ("packages/docs/content", "README.md")

# The graded suite: zod 4's classic API tests (89 files). The verifier restores this directory
# from the pristine tarball, plus the files vitest loads to run it (PRISTINE_EXTRA): the root and
# package configs, the setup file they name and the tsconfigs the type check reads.
TESTS_DIR = "packages/zod/src/v4/classic/tests"
TEST_CONFIG = "vitest.config.ts"
PRISTINE_EXTRA = (
    "vitest.config.ts",
    "vitest.compile.config.ts",
    "packages/zod/vitest.config.ts",
    "scripts/fail-on-console.ts",
    "tsconfig.json",
    "packages/zod/tsconfig.json",
    "packages/zod/tsconfig.test.json",
)
FEATURE_SUFFIX = ".test.ts"

# Generation-stage test-writing rules (unused until a zod generation run).
BANNED_TEST_CALLS = ()
WRAPPING_CALLS = ()
WIDTH_SETTINGS = ()

# DECISION: shuffle file order only. zod's suite orders tests inside a file on purpose
# (instance-footprint.test.ts "a subclass's own members survive the install" relies on earlier
# tests having built ZodNumber's prototype, and says so); with --sequence.shuffle it failed under
# the random and seed-3 orders in the first probe, every time. zod never shuffles tests itself.
RANDOM_ORDER_ARGS = ("--sequence.shuffle.files", "--sequence.seed={seed}")

VENV_BIN = "node_modules/.bin"
# pnpm puts a node_modules in the root and in workspace packages; none is the agent's work.
PROTECTED = ("node_modules", "*/node_modules/*")

# CI=true: vitest never writes snapshots and fails on a missing one instead.
ENV = {"CI": "true", "COREPACK_ENABLE_NETWORK": "0"}

# Last build step: the zod the tests import is the checkout, vitest is the locked one, and the
# install left nothing else outside git (the collect step would carry it into every patch).
BUILD_CHECK = (
    'test "$(readlink -f node_modules/zod)" = /app/packages/zod'
    ' && test -z "$(git status --porcelain --ignored | grep -v node_modules/)"'
    " && vitest --version && python3 --version"
)


def run_args(
    junit: str, targets: Sequence[str] = (), config: str | None = None, rootdir: str | None = None
) -> list[str]:
    """vitest reads its config in place (it resolves files relative to itself), so config and
    rootdir are unused: the verifier restores the config files from the pristine tarball."""
    return ["--reporter=junit", f"--outputFile={junit}", *targets]


def collect_cmd(
    targets: Sequence[str] = (), config: str | None = None, rootdir: str | None = None
) -> list[str]:
    """`vitest list` as JSON. It writes JSON reliably only to a file, so the command prints it."""
    listing = [*TEST_CMD[2:], "--json=/tmp/factory_collect.json", *targets]
    return [
        "bash",
        "-c",
        'rm -f /tmp/factory_collect.json; vitest list "$@" > /dev/null 2>&1;'
        " cat /tmp/factory_collect.json",
        "collect",
        *listing,
    ]


def parse_collected(stdout: str, workdir: str) -> list[str]:
    """IDs in the JUnit form: `<path from workdir>::<suite > test>`. vitest lists each test twice
    (the run and its type check); the IDs are a set. Lines before the JSON (G1 prints the patch
    check's exit code first) are skipped."""
    start = 0 if stdout.startswith("[") else stdout.find("\n[") + 1
    try:
        items = json.loads(stdout[start:])
    except json.JSONDecodeError:
        return []
    ids = {
        f"{PurePosixPath(i['file']).relative_to(workdir)}::{i['name']}"
        for i in items
        if str(i.get("file", "")).startswith(workdir.rstrip("/") + "/")
    }
    return sorted(ids)


def select_args(nodeid: str) -> list[str]:
    """Run one test: its file, and -t matching its full name. vitest joins suite and test names
    with a space for -t (" > " in JUnit); the type check prefixes the file path."""
    path, _, name = nodeid.partition("::")
    literal = re.sub(r"[.*+?^${}()|[\]\\]", r"\\\g<0>", name.replace(" > ", " "))  # JS-safe
    return [path, "-t", r"^(\S+\.test\.ts )?" + literal + "$"]


def order_env(seed: int) -> dict[str, str]:
    """G4's random order reaches the unchanged test.sh through the validation image's preload."""
    order = " ".join(a.format(seed=seed) for a in RANDOM_ORDER_ARGS)
    return {"FACTORY_G4_ARGS": order, "NODE_OPTIONS": f"--require={environment.NODE_EFFECTS_PATH}"}

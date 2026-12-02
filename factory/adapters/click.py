"""pallets/click: how the repository installs and tests itself.

Everything specific to the target repository lives here or in factory.toml (hard rule 5).
"""

# DECISION (needs organiser confirmation, see HUMAN_TODO.md): Debian `less`. click's repo does
# not declare it, but tests/test_utils/test_echo_via_pager.py runs `less` as a real pager and 24
# tests fail without it (pager output empty). click's CI runners (GitHub ubuntu images) ship it,
# so the image matches the environment the repo's own suite is run in.
SYSTEM_PACKAGES = ("less",)

# Tool binaries copied in from digest-pinned images: (image, path in image, path here).
# click pins no uv version (its CI uses setup-uv with no version, i.e. the latest), so the
# factory pins the latest release when this was written (0.13.11, 2026-12-02) by index digest;
# `uv sync --locked` below proves it reads click's uv.lock (lock revision 3).
COPY_FROM = (
    (
        "ghcr.io/astral-sh/uv:0.13.11"
        "@sha256:1ea230654c80de5037be1cee4885211349a1cbae3606d4d69c9bd975783759e1",
        "/uv",
        "/usr/local/bin/uv",
    ),
)

# Read from the repository at the base commit, not assumed: pyproject.toml declares its test
# dependencies as the `tests` dependency group (just pytest), locked in uv.lock, and the tox
# config installs them with uv from the lock (`uv-venv-lock-runner`, frozen constraints).
# DEPARTURE, on purpose: tox tests a built wheel (`package = "wheel"`); the image installs click
# editable from src/ instead (uv sync's default), because the evaluated agent edits src/ and the
# tests must import those edits without a rebuild step. The pytest options tox adds
# (`-v --tb=short --basetemp=...`) only change output and temp location, so TEST_CMD omits them.
INSTALL = (
    "UV_PYTHON_DOWNLOADS=never uv sync --locked --no-cache --no-default-groups --group tests",
)

# Added only in the derived validation image (G4 and probe ordering), never the shipped one:
# click's own `tests-random` dependency group (pytest-randomly, pytest-xdist), from uv.lock.
VALIDATION_INSTALL = (
    "UV_OFFLINE=0 UV_PYTHON_DOWNLOADS=never uv sync --locked --no-cache --no-default-groups"
    " --group tests-random",
)

# The repo's own test command, run from the workdir. Its pytest config (pyproject) applies.
# -P keeps the working directory off sys.path (Python >= 3.11), so a planted pytest.py or other
# top-level module in the checkout cannot replace an installed one.
TEST_CMD = ("python", "-P", "-m", "pytest", "-p", "no:cacheprovider")

# What the miner reads (relative to the workdir): the package source, and the human-facing
# documents the docs index and the novelty gate search.
SOURCE_DIR = "src/click"
PACKAGE = "click"
DOC_PATHS = ("docs", "examples", "CHANGES.md", "README.md")

# The repo's test directory and the file holding its pytest config (relative to the workdir).
# Packages ship a pristine copy of both; the verifier never trusts the agent's versions.
TESTS_DIR = "tests"
TEST_CONFIG = "pyproject.toml"

# Test-writing rules that name repo APIs (the generic test-writer stage reads them from here):
# calls a generated test may not make, calls that render wrapped output, and the settings that
# pin the width for those (PROMPT.md section 4: "set terminal width explicitly where output wraps").
BANNED_TEST_CALLS = ("isolated_filesystem",)
WRAPPING_CALLS = ("--help", "get_help", "format_help", "get_usage", "echo_via_pager", "wrap_text")
WIDTH_SETTINGS = ("terminal_width", "max_content_width", "COLUMNS", "width=")

# Extra arguments for a random-order run in the validation image; {seed} is filled in.
RANDOM_ORDER_ARGS = ("-p", "randomly", "--randomly-seed={seed}")

# Directory (relative to the workdir) whose executables go first on PATH.
VENV_BIN = ".venv/bin"

# Set after install so nothing is fetched at test time even if a test tries.
ENV = {"UV_OFFLINE": "1", "PIP_NO_INDEX": "1", "PYTHONDONTWRITEBYTECODE": "1"}

# Last build step: fails the build unless the code under test is the checkout, not a copy.
BUILD_CHECK = (
    'python -c "import click, pytest, sys; '
    "assert click.__file__.startswith('/app/src/'), click.__file__; "
    "print('click', click.__file__, 'pytest', pytest.__version__, sys.version.split()[0])\""
)

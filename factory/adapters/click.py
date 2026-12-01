"""pallets/click: how the repository installs and tests itself.

Everything specific to the target repository lives here or in factory.toml (hard rule 5).
"""

# Read from the repository at the base commit, not assumed: pyproject.toml declares its test
# dependencies as the `tests` dependency group (just pytest), locked in uv.lock, and the
# project's tox config installs them with uv (`uv-venv-lock-runner`, frozen constraints).
# So the image runs `uv sync --locked` with only that group; uv installs click itself
# editable from src/, so edits an agent makes are what the tests import.
INSTALL = (
    "pip install --no-cache-dir uv==0.13.11",
    "UV_PYTHON_DOWNLOADS=never uv sync --locked --no-cache --no-default-groups --group tests",
)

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

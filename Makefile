PY ?= .venv/bin/python
FACTORY = $(PY) -m factory

.PHONY: install check status probe generate reproduce verify

install:
	$(PY) -m pip install -e ".[dev]"

check:
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .
	$(PY) -m pytest

status:
	$(FACTORY) status

# The targets below call factory subcommands that land in later milestones;
# until then they fail with argparse's "invalid choice" error.
probe:
	$(FACTORY) probe

generate:
	$(FACTORY) generate

reproduce:
	$(FACTORY) reproduce

verify:
	$(FACTORY) verify

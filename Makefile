# Interpreter used to create the virtualenv; needs Python >= 3.12 (Harbor 0.25.0 requires it).
PYTHON ?= python3
VENV = .venv
PY = $(VENV)/bin/python
FACTORY = $(PY) -m factory
INSTALLED = $(VENV)/.installed

.PHONY: install lock check status probe generate reproduce verify

$(PY):
	$(PYTHON) -m venv $(VENV)

# Reinstalls only when the dependency declarations change.
$(INSTALLED): pyproject.toml constraints.txt | $(PY)
	$(PY) -m pip install -c constraints.txt -e ".[dev]"
	touch $@

install: $(INSTALLED)

# Regenerate the lock after changing dependencies in pyproject.toml.
lock: $(INSTALLED)
	$(PY) -m pip freeze --exclude-editable > constraints.txt

check: $(INSTALLED)
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .
	$(PY) -m pytest

status: $(INSTALLED)
	$(FACTORY) status

# The targets below call factory subcommands that land in later milestones;
# until then they fail with argparse's "invalid choice" error.
probe: $(INSTALLED)
	$(FACTORY) probe

generate: $(INSTALLED)
	$(FACTORY) generate --tasks 5

reproduce: $(INSTALLED)
	$(FACTORY) reproduce

verify: $(INSTALLED)
	$(FACTORY) verify

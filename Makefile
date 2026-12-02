# Interpreter used to create the virtualenv; needs Python >= 3.12 (Harbor 0.25.0 requires it).
PYTHON ?= python3
VENV ?= .venv
PY = $(VENV)/bin/python
FACTORY = $(PY) -m factory
INSTALLED = $(VENV)/.installed

.PHONY: install lock check status probe generate reproduce verify pipeline-image pipeline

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

probe: $(INSTALLED)
	$(FACTORY) probe

generate: $(INSTALLED)
	$(FACTORY) generate --tasks 5

reproduce: $(INSTALLED)
	$(FACTORY) reproduce

verify: $(INSTALLED)
	$(FACTORY) verify

# The pipeline in a container that drives the host Docker daemon (6.2, 6.5): `make pipeline
# TARGET=verify`. The repo is mounted at the same path inside and out, and all of the run's state
# (venv, HOME, TMPDIR) lives in the gitignored .pipeline/ dir, so bind mounts resolve on the host
# daemon and nothing is written outside the repo. The socket is DOCKER_SOCK, else DOCKER_HOST
# (unix://...), else /var/run/docker.sock; its group is read inside a container (no host `stat`).
PIPELINE_IMAGE = factory-pipeline:local
TARGET ?= verify
DOCKER_SOCK ?= $(or $(patsubst unix://%,%,$(filter unix://%,$(DOCKER_HOST))),/var/run/docker.sock)
PIPELINE_STATE = $(CURDIR)/.pipeline

pipeline-image:
	docker build -q -f docker/pipeline.Dockerfile -t $(PIPELINE_IMAGE) docker

pipeline: pipeline-image
	@test -S "$(DOCKER_SOCK)" || { echo "pipeline: no Docker socket at $(DOCKER_SOCK); set DOCKER_SOCK" >&2; exit 1; }
	@gid=$$(docker run --rm -v "$(DOCKER_SOCK)":/s --entrypoint stat $(PIPELINE_IMAGE) -c %g /s); \
	test -n "$$gid" || { echo "pipeline: cannot read the group of $(DOCKER_SOCK)" >&2; exit 1; }; \
	mkdir -p "$(PIPELINE_STATE)/home" "$(PIPELINE_STATE)/tmp"; \
	docker run --rm -v "$(DOCKER_SOCK)":/var/run/docker.sock -v "$(CURDIR)":"$(CURDIR)" \
		-w "$(CURDIR)" --user "$$(id -u):$$(id -g)" --group-add "$$gid" \
		-e VENV="$(PIPELINE_STATE)/venv" -e HOME="$(PIPELINE_STATE)/home" \
		-e TMPDIR="$(PIPELINE_STATE)/tmp" $(PIPELINE_IMAGE) make install $(TARGET)

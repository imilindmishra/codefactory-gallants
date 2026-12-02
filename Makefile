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

# The pipeline in a container that drives the host Docker daemon (6.2): `make pipeline
# TARGET=verify`. Same repo path inside and out, /tmp shared, host user and docker group, so bind
# mounts and file ownership work as on the host.
PIPELINE_IMAGE = factory-pipeline:local
TARGET ?= verify
DOCKER_GID = $(shell stat -c %g /var/run/docker.sock)

pipeline-image:
	docker build -q -f docker/pipeline.Dockerfile -t $(PIPELINE_IMAGE) docker

pipeline: pipeline-image
	docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v $(CURDIR):$(CURDIR) \
		-v /tmp:/tmp -w $(CURDIR) --user $(shell id -u):$(shell id -g) \
		--group-add $(DOCKER_GID) $(PIPELINE_IMAGE) make install $(TARGET)

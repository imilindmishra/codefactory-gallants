# The factory's own pipeline image (6.2): the factory runs here and drives the HOST Docker daemon
# through its socket, so task images, verifier containers and Harbor trials are siblings of this
# container. Run it with `make pipeline TARGET=verify` (see README.md): the repo is mounted at the
# same path as on the host, because bind mounts are resolved by the host daemon.
# Pinned by digest (docker buildx imagetools inspect, 2026-12-02).
FROM docker:29-cli@sha256:4e60c31615e83523afbb59773b25d055c0da9edcd5f80a4c6a6eebad49de1a25 AS cli
FROM docker/buildx-bin:0.30.1@sha256:cc16bd35c1bbdde2c9d4ee08cf33be55b17e6ed2188816292dbde51064105e25 AS buildx
FROM docker/compose-bin:v2.40.3@sha256:e39da8206cc48c6e2c99ce371935eef9d7eff7db600a993fd357de8b75621edf AS compose

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update \
    && apt-get install -y --no-install-recommends git make \
    && rm -rf /var/lib/apt/lists/*
COPY --from=cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=buildx /buildx /usr/libexec/docker/cli-plugins/docker-buildx
COPY --from=compose /docker-compose /usr/libexec/docker/cli-plugins/docker-compose
# VENV, HOME and TMPDIR are set by `make pipeline` to a gitignored .pipeline/ dir inside the
# repo: the run writes nothing outside the repository (hard rule 8), and every temp dir it
# bind-mounts into sibling containers is at a path the host daemon can see.
ENV PYTHON=python3.12

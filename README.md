# Click Task Factory

Generates Harbor task packages from [pallets/click](https://github.com/pallets/click) at a pinned
commit and proves each package with executable gates (G1–G7). Rules: `PROMPT.md`; progress:
`IMPLEMENTATION_PLAN.md`.

## Requirements

Both routes need, on the host:

- Docker with the buildx plugin (the gates build and run task images; Harbor's no-network mode
  needs buildx), and a user allowed to use the Docker socket;
- `make`, `git`, `id` and a POSIX shell;
- network access the first time (base images, Python packages, click at the pinned commit).

Route B also needs Python ≥ 3.12 on the host. A model API key is needed only for `make generate`
(provider and key variable names in `factory.toml`); `make check`, `make verify` and
`make reproduce` need no key.

## Setup and the one command

From a fresh clone, either way works:

```bash
# A. Pipeline container: the factory runs in a container that drives the host Docker daemon
#    through its socket. All of its state (venv, HOME, TMPDIR) stays in .pipeline/ in the repo.
#    The socket is DOCKER_SOCK, else a unix:// DOCKER_HOST, else /var/run/docker.sock.
make pipeline TARGET=verify

# B. Fallback: a virtualenv on the host.
make install          # creates .venv (PYTHON=python3.12 if python3 is older)
make verify
```

`make verify` prints exactly one line and exits accordingly:

```
FACTORY_VERIFY: PASS tasks=5 min_level=L4
FACTORY_VERIFY: FAIL <reasons>
```

It re-runs every deterministic gate on the shipped packages in `output/tasks` with no API keys and
fails unless they are committed factory output, all at a shipping level and a full selection.

**Current state:** no tasks ship yet (generating them needs a model key, plan item 5.2), so today
both routes print `FACTORY_VERIFY: FAIL found 0 tasks in .../output/tasks, expected 5; ...` and
exit non-zero. That is the expected result until `make generate` has been run with a key.

## Other targets

| Target | What it does |
| --- | --- |
| `make check` | lint, format check and the factory's unit tests (Docker needed, ~2.5 min) |
| `make status` | milestone table |
| `make probe` | runs the base suite in the environment image; writes `reports/probe.json` |
| `make generate` | five tasks with a live model (needs a key) |
| `make reproduce` | rebuilds the shipped packages from the LLM cache and compares tree hashes |
| `make pipeline TARGET=<t>` | runs `make install <t>` inside the pipeline container |

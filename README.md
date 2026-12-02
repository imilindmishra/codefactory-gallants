# Click Task Factory

Generates Harbor task packages from [pallets/click](https://github.com/pallets/click) at a pinned
commit and proves each package with executable gates (G1–G7). Rules: `PROMPT.md`; progress:
`IMPLEMENTATION_PLAN.md`.

## Requirements

- Docker with buildx (the gates build and run task images; Harbor's no-network mode needs buildx).
- Either Python ≥ 3.12 and `make` on the host, or nothing else at all if you use the pipeline
  container below.
- A model API key only for `make generate` (provider and key variable names in `factory.toml`).
  `make check`, `make verify` and `make reproduce` need no key.

## Setup and the one command

From a fresh clone, either way works:

```bash
# A. Pipeline container (only Docker needed): the factory runs in a container that drives the
#    host Docker daemon through its socket.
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

## Other targets

| Target | What it does |
| --- | --- |
| `make check` | lint, format check and the factory's unit tests (Docker needed, ~2.5 min) |
| `make status` | milestone table |
| `make probe` | runs the base suite in the environment image; writes `reports/probe.json` |
| `make generate` | five tasks with a live model (needs a key) |
| `make reproduce` | rebuilds the shipped packages from the LLM cache and compares tree hashes |
| `make pipeline TARGET=<t>` | runs `make install <t>` inside the pipeline container |

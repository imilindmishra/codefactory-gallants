# AGENTS.md

Operational notes for the build loop. Keep under 80 lines; not a diary.

## Loop
- The prompt is `PROMPT.md` (renamed from `prompt.mc` in iteration 1). Re-read it every iteration.
- Memory is this file, `IMPLEMENTATION_PLAN.md`, `BLOCKED.md` and `git log --oneline -15`.
- One plan item per iteration; commit locally; never push, publish or submit.

## Mode: code-only
- No model API key is set. Build and unit-test every component against `FakeAgentRunner`.
- Items whose acceptance needs a live model are marked `needs-key` in the plan
  (no attempts counted, not added to `BLOCKED.md`).
- Docker and Harbor nop/oracle runs need no key and must still be proven.

## Environment (observed 2026-12-02)
- Python 3.13.7; virtualenv at `.venv/` (self-ignoring). Use `.venv/bin/python`, `.venv/bin/harbor`.
- `harbor --version` -> 0.25.0 (already installed in `.venv`). Section 6 mechanics NOT yet confirmed (M0.3).
- `ruff` and `pytest` import in `.venv`.
- Docker server 29.1.3. `uv` is not installed; use `pip`.
- Deadline: 6 Dec 2026, 11:55 PM IST.

## Commands
- (none yet; `make check` arrives with M0.1)

# HUMAN_TODO

Things only a human can do or confirm. Deadline (AGENTS.md): 6 Dec 2026, 23:55 IST.

## Environment and models

- [x] (done 2026-12-02, buildx 0.30.1) Install the Docker buildx plugin on the build host (`sudo apt install docker-buildx`, or Docker's
  `docker-buildx-plugin`). Harbor 0.25.0 needs it to run any task with `network_mode = "no-network"`.
- [x] (decided 2026-12-02, item 2.0) Verifier mode: tasks use a separate verifier container fed by
  the agent's patch, so `harbor lint` is clean on its default rules. No organiser input needed.
- [x] (decided 2026-12-02 by the user) Models: Anthropic only, Sonnet and Haiku, never Opus or
  Fable. `factory.toml` sets claude-sonnet-5-5 for most roles and claude-haiku-5-5 for agent C and
  the second triage judge, with prices; the key is `ANTHROPIC_API_KEY`, kept in the git-ignored
  `.env`.
- [ ] Rotate the Anthropic API key once the work is done: it was pasted into a chat on 2026-12-02.
- [ ] Approve the full five-task generation (`make generate`, about $10-15 of the $25 budget by
  the first live run's cost), then review and commit `output/`, `reports/` and `cache/llm/`.

## Confirm with the organisers

- [ ] That `base_commit` under `[metadata]` in `task.toml` is acceptable. Harbor 0.25.0 lint rejects
  it as a top-level key (`unknown-config-field`), and `specs/` has no guide template.
- [ ] That adding Debian `less` to the task image is acceptable. click's repo does not declare it,
  but 24 of its pager tests need it and click's CI runners ship it.

## Before submitting

- [ ] Read each shipped task's `instruction.md` and `card.html` (`output/evidence/<task>/`): the
  gates prove the tests and the reference agree, not that the feature is one click should have.
- [ ] Record the walkthrough video from `docs/DEMO_SCRIPT.md`.
- [ ] Build the deck PDF from `docs/DECK_OUTLINE.md`.
- [ ] Update the README "Current state" and `docs/BRIEF.txt` with the PASS line from `make verify`
  once five tasks ship (`python scripts/check_docs.py` must still pass).
- [ ] Fill in and send the submission form: repository link, video link, deck PDF, the models used
  (TECHNICAL.md, "Models and agents used").
- [ ] Confirm nothing secret is committed: `git log -p | grep -i "sk-ant"` prints nothing, and
  `.env` stays untracked.

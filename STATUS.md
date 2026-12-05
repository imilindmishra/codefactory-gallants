# Status (5 Dec 2026)

The live run is done: five tasks ship, and the no-key check passes on them. This page sums up where
the project stands and what is still open. Details are in `IMPLEMENTATION_PLAN.md` and `BLOCKED.md`.

## In short

| Item | State |
| --- | --- |
| Five tasks in `output/tasks` | done, all at level L5 (shipping needs L4) |
| `make verify` with no API key | `FACTORY_VERIFY: PASS tasks=5 min_level=L5` |
| Same check in a fresh clone | PASS |
| `make check` | 828 tests pass |
| Plan checklist | 112 items ticked, 3 blocked (7.3, 7.4, 7.6) |
| Live G9, G10, G11 on the five tasks | ran, all FAIL (see "Still open") |
| `make reproduce` | not done yet |
| `.loop/COMPLETE` (PROMPT.md's last step) | not created yet |
| Walkthrough video, submission form | for a human |

## The five tasks

All five pass gates G1-G8. G8 means a second model (Haiku 5.5) solved each task on its own.

| Task | What the agent must build |
| --- | --- |
| callable-help-text-evaluated-lazily | Accept a callable for `help=` on `Option` and `Argument` |
| clirunner-can-hide-the-host-environment | Let CliRunner hide the host environment |
| duplicate-command-name-detection-in-group | Add `on_duplicate` option to `click.Group` for duplicate command names |
| result-output-lines-and-stderr-lines-helpers | Add line-list helpers to `click.testing.Result` |
| show-full-help-page-on-usage-errors | Show the full help page on usage errors |

How they were found (`reports/funnel.json`):

```
165 ideas -> 161 valid -> 63 new -> 55 packaged -> 7 passed the gates -> 5 selected
```

The selection keeps tasks that touch different code, so the five are independent of each other.

## Proof

- `env -u ANTHROPIC_API_KEY FACTORY_REPLAY=1 make verify` printed
  `FACTORY_VERIFY: PASS tasks=5 min_level=L5` at commits 4f7849a, 6251260 and 01637f3. The commits
  after 01637f3 change only the cost log and docs.
- A fresh `git clone` in a new directory, with the README steps (`make install`, `make verify`) and
  no key, printed the same PASS line at 4f7849a and at 6251260. The clone stayed clean.
- To check it yourself: `make install && make verify` (no key needed). For one task's gates and
  level, certify a copy of its evidence, so `output/evidence` stays clean:
  `mkdir -p build/certify && cp -R output/evidence/<task> build/certify/ && .venv/bin/factory certify output/tasks/<task> --evidence-dir build/certify`.

## Spend

From `reports/cost.jsonl` plus `reports/manual_fixes.jsonl`:

| Step | USD |
| --- | --- |
| Before this handoff | 51.96 |
| Run 1 (three tasks) | 1.73 |
| Runs 2 and 3 (five tasks) | 34.56 |
| Live G9, G10, G11 | 1.00 |
| G10 red-team rerun | 0.42 |
| Total | 89.67 |

Run 2 was stopped to restart it with 4 workers; run 3 reused its saved model replies. The G11 agents
never started, so they made no model calls.

## Still open

1. **G9 (plan 7.4):** fails on all five. G9 cuts one requirement from the task text and checks that
   the agent then fails that requirement's tests. For 24 of 28 requirements the agent still passed:
   the rest of the task text already carries what the cut requirement said
   (`output/evidence/*/G9.json`). Fix: a spec writer that does not repeat requirements, then a new
   paid run.
2. **G10 adaptive red team (plan 7.6):** every fixed cheat scored 0, which is good. But the AI
   attacker's second reply came back empty on all five tasks, twice, so there is no attacker result.
   Fix: another model or prompt for the attacker.
3. **G11 (plan 7.3):** the task containers have no internet (`network_mode = "no-network"`, set in
   `factory/packager.py`). Both agents (claude-code, terminus-2) install tools when they start, so
   none started. Fix: agents built into the image, or internet only while the agent sets up.
4. **No time limit on test runs:** `determinism._run_test_sh` sets none. During the runs, a watchdog
   script stopped test runs that hung for over 5 minutes above 1 GiB of memory. A stopped run records
   the same result (no test report, no reward) as one the memory limit kills.
5. **`make reproduce`:** not done. It rebuilds the five tasks from saved model replies and checks
   that they come out byte for byte the same. It takes about as long as the generate run (about 8
   hours). The first try was stopped early.
6. **`.loop/COMPLETE`:** not created yet. PROMPT.md allows M7 items that are blocked for a documented
   reason, so it can follow one more verify.
7. **Walkthrough video and submission form:** for a human.

HANDOFF.md forbids factory code changes in this run, so the fixes in items 1-4 need a human's
decision. Passing G9 and G10 would lift every task to L6; G11 is a badge and does not change the
level.

## Commits in this handoff

| Commit | What |
| --- | --- |
| 7f1c176 | image and probe on this host |
| 1674646 | two test fixes for Docker on macOS |
| c8820af | run 1: three tasks |
| 0f3e6da | up to 10 proposal rounds |
| 4cdbbe6 | 4 workers on this host |
| 4f7849a | run 3: five tasks shipped |
| 6251260 | live G9, G10, G11 evidence |
| 01637f3 | plan, BLOCKED.md and README updated |
| b02099b | G10 red-team rerun |

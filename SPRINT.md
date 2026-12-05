# Sprint plan: Innodata Track 1, submit by 6 Dec 2026, 23:59 IST

**Paths:** every path in this plan is relative to the repo root, `codefactory-gallants/` (for example `factory/packager.py` means `codefactory-gallants/factory/packager.py`). Nothing depends on where the repo is cloned. Run all commands from `codefactory-gallants/` unless a step says `targets/zod/`.

## Context

Five click tasks ship at L5 and `make verify` passes, but the entry is not submittable or competitive yet:

- **Not submittable:** private repo, no video, no deck on the organisers' template, nothing on the dashboard.
- **Reusability unproven:** the judge said "reusable pipeline" twice. Zod has an adapter and a hand-written fixture at L4, but has never been through `factory generate`. Mine, propose, novelty, spec, solve, testgen, repair, wrong and select are Python-only, and three paths abort a zod run outright.
- **Three live gates failed:** G9 (24 of 28 requirements are restated elsewhere in the instruction), G10 adaptive (the attacker's second reply is empty), G11 (agents cannot install under no-network).
- **Verifier and run gaps:** `test.sh` never removes a planted `reward.json`, which Harbor reads first; about 12 `docker run` calls have no timeout or memory cap; no CI; no raw Harbor run files; README opens with requirements instead of results.

Decisions taken: about 40 USD more Anthropic spend plus a 15 USD OpenAI key; all Docker work on the 18 GB Mac; repair the same five click tasks; two or three people.

**Outcome wanted:** main prints `FACTORY_VERIFY: PASS tasks=5 min_level=L5` (or better) on rebuilt, hardened packages; `make verify-zod` prints PASS for two live-generated zod tasks; G10 adaptive and G11 have real results; CI is green; video, deck and dashboard are done with hours to spare.

## The rule that shapes everything

`factory/evidence/provenance.py:51` hashes `factory/`, `factory.toml` and `constraints.txt` into every evidence file. Any committed change there makes all evidence stale, and verify drops to `min_level=L4` until G8 is re-run. So:

1. **Tag the current commit `submit-v1` and never move it.** It is the guaranteed submission.
2. **All factory code changes land on branch `v2`, batched to one code freeze.** Evidence is regenerated once, after the freeze.
3. **Docs, `scripts/`, `.github/`, `tests/*.py` and `Makefile` do not stale anything**, so that lane commits to `main` from the first hour.
4. **Click prompts stay byte-identical.** The LLM cache key is `sha256(provider, base_url, model, messages, params)` (`factory/agents/runner.py:98-111`); identical prompts mean click's G8 and the rebuild replay from `cache/llm/` for free. Zod gets its own prompt files; existing ones are not templated.
5. **Never edit `output/tasks` by hand, never weaken a gate, never fake a number.** Packages change only by re-running the factory.

## Timeline (IST)

| When | Phase |
|---|---|
| T0 to T0+1 h | Phase 0: safety tag, Mac setup, contract commit |
| T0+1 h onward, 5 Dec | Phase 1: nine code lanes and the docs lane in parallel; each lane merges to `v2` as soon as it is green (no merge party); humans start video and deck |
| As soon as K1, K2 and Z1-Z4 are merged (target 19:00) | Zod train leaves early: scripted run, live smoke run, then the real zod run from a pinned worktree (target start 21:00) |
| By 23:30 | Remaining click lanes (K3, K4, K5) merged; **code freeze 23:30** |
| 23:30 to about 07:30, 6 Dec | Phase 3: click rebuild and click live gates on the Mac; the zod run is already under way and finishes in the same window |
| 08:00 to 15:00 | Phase 4: decide v2 or v1 at 08:00, final numbers into docs, CI green, clean-machine check, record video |
| 15:00 to 20:00 | Phase 5: go public, submit. Team changes close 16:06. Target submit time 20:00; the rest is buffer |

**Speed-ups adopted** (about 3 to 5 hours off the critical path, no gate weakened): streaming merges; the zod run starts about 2.5 hours earlier from a pinned worktree; calibration runs one attempt first with tasks in parallel; one local `make verify` instead of two, with CI and the clean-machine run as the fresh-clone proof; exploits and red team run with tasks in parallel.

**Not adopted:** Vitest pool or isolation changes (they alter the target repo's own test setup, would need a new 22-minute probe, and the adapter already records that reordering tests inside a file breaks one zod test; `node_modules` is already inside the image); cloud sandboxes for Harbor (new accounts and an unproven network path the night before; calibration's install allowlist relies on the local Docker sidecar).

## Phase 0 (one hour, blocks the lanes)

Human on the Mac:
- `git pull`, `make install`, `factory image && factory probe`, and the same in `targets/zod/`. Set Docker Desktop memory to about 14 GB.
- Rotate the Anthropic key (it was pasted in a chat on 2 Dec). Put the new key and `OPENAI_API_KEY` in `.env` only.
- Secret-history check: a scan of all git history for Anthropic and OpenAI key patterns found 0 hits on 5 Dec. Re-run the grep from `HUMAN_TODO.md` once more just before going public.
- Download the deck template from the dashboard Resources tab and confirm the team is formed.
- **Optional, 15 minutes, revert if it fails:** switch the Mac to a faster container runtime (OrbStack, or Docker Desktop's newer VM option if the setting exists). Accept it only if `factory mechanics` (about 2 minutes; it re-proves Harbor's no-network mode, which needs kernel nftables support) and `make check` both pass. If either fails, go back to the runtime that produced the shipped evidence. Do not count on a specific speed-up: `node_modules` and the repo already live inside the image, so bind-mount gains are small.
- **Optional:** if a second machine with 16 GB or more (native Linux is best) is available, run the zod train there instead of on the Mac. Nothing else in the plan changes, because the zod run already uses its own pinned checkout.

Lead agent, one commit on `v2` so lanes can branch with fixed signatures:
- `git tag submit-v1`; create `v2`; commit this plan as `SPRINT.md` so the Mac sessions can read it.
- `factory/prompts/__init__.py`: `path(adapter, name)` returns `prompts/<adapter.PROMPT_VARIANT>/<name>.md` if it exists, else `prompts/<name>.md`.
- `factory/testrun.py` getters with click defaults: `source_suffix` (`.py`), `module_files`, `code_fence` (`python`), `source_limit` (60000), `doc_suffixes`, `text_suffixes`, `solve_targets` (`()`).
- `factory/environment.py`: `docker_run(args, *, timeout, input=None)` adds `--name factory-<uuid>` and an optional `--memory` from `[docker] memory`; on timeout it runs `docker kill` and `docker rm -f` and returns code 124.
- `tests/test_cli.py:66`: the "no target named in pipeline code" test checks every module name in `factory/adapters/`, not only click.
- `factory/stages/generate.py`: the five zod guards (lines 43, 218, 329, 365-366, 422): pass the adapter to select, and skip semantic mutants and the G8 step when the adapter sets `SEMANTIC_MUTANTS = False` or `INDEPENDENT_SOLVER = False` (both default True, so click is unchanged). Landing them here means no zod lane waits on K5, and K5 is the only later editor of `generate.py`.

## Phase 1: parallel lanes

Each lane is one coding agent in its own git worktree off `v2`. File ownership is disjoint. `factory/cli.py` and `factory.toml` are shared: a lane edits only its own `cmd_*` block or its own section. Agents run ruff and their own non-Docker tests; the integrator runs `make check` on the Mac after each merge.

### Click hardening

| Lane | Work | Owns |
|---|---|---|
| K1 Timeouts | Adopt `docker_run` (900 s) in the gate call sites; `mutation.py:142` gets `(n+1) * PER_MUTANT_TIMEOUT + 300`. A killed run grades as no junit, no reward. `determinism._run_test_sh` reads the reward as Harbor does: `reward.json` first, parse error gives None. `TemporaryDirectory(ignore_cleanup_errors=True)`. | `gates/determinism.py`, `gates/core.py`, `gates/trace.py`, `gates/mutation.py`, `[docker]` |
| K2 Verifier | `packager.py:117` becomes `rm -rf "$REWARD" @LOGS@/verifier/reward.json` (after `kill -9 -1`). 13th static exploit `planted_reward_json`. Exploit test in the `tests/test_packager.py` pattern: scores 0.0 with the fix, 1.0 with the `rm` removed. `exploits.judge` also requires `declined == 0`. | `packager.py`, `gates/exploits.py`, `tests/test_packager.py`, `tests/test_exploits.py` |
| K3 Second vendor | Provider key `max_tokens_param` renames the body field in `run()` only (not in `params()`, which feeds the cache key). Cost row gains `finish_reason` and `refusal`. `EmptyReply(AgentError)`. Add `[providers.openai]`, point `[roles.redteam]` at it, add `[prices]`. Leave `providers.secondary` alone. `redteam.run` records a declined attempt instead of writing nothing. Pick model ids from the account's model list and smoke-test one call. | `agents/runner.py`, `gates/redteam.py`, `cmd_redteam`, provider/role/price sections |
| K4 Calibration | `harbor.run_trial(..., extra=())` passes `--allow-environment-host` (agent install hosts) and `--agent-setup-timeout-multiplier`. `[calibration] setup_hosts`, `setup_timeout_multiplier`, `agents = claude-code + codex`. Raise the 1800 s timeout; `TimeoutExpired` becomes a null reward. Log trial cost with `advisory.log_cost`. Shipped packages keep `no-network`. | `harbor.py`, `gates/calibration.py`, `cmd_calibrate`, `[calibration]` |
| K5 G9 and rebuild | `generate(..., only=None)` plus `--candidates-from reports/selection.json` (the seven gate-passers; skipped cards stay in their batch so boundaries match the recorded run). `_g9_step` after `_g8_step`: run G9, one `repair` call with new `prompts/g9_spec_repair.md` ("state each fact once, in the requirement that owns it"), accept only with unchanged ids and tags, repackage, G1-G8, G9; keep only if the level holds and the needed-count rises, else restore. `ablation.judge` reports `independence: {needed, ablated}`. Record run start and finish in `funnel.json`. Sole editor of `generate.py` after Phase 0. | `stages/generate.py`, `gates/ablation.py`, `gates/independent.py`, new prompt, `cmd_g9`, generate parser |

The G9 gate rule does not change, and `spec.md` does not change (that would cost about 35 USD, 8 hours and a different task set). Expect the 4-of-28 score to rise; a full G9 pass is unlikely and will be reported as it is.

### Zod generation

| Lane | Work | Owns |
|---|---|---|
| Z1 Adapter | `declarations(source)` regex helper shared by `symbols`, `symbol_source`, `owners`; `check_tests`, `new_names`, `name_pattern`; constants `PROMPT_VARIANT = "vitest"`, `SOURCE_LIMIT = 160_000`, `SOLVE_TARGETS`, `SEMANTIC_MUTANTS = False`, `INDEPENDENT_SOLVER = False`. | `adapters/zod.py`, new `tests/test_zod_generation.py` |
| Z2 Front stages | `mine`, `propose`, `novelty`, `spec`, `solve` call the adapter hooks and `prompts.path`; `solve._check_path` refuses nested test paths; `check_in_container` passes `solve_targets` and uses `docker_run`. | `stages/{mine,propose,novelty,spec,solve}.py`, new `tests/test_seams_front.py` |
| Z3 Back stages | `testgen.check` delegates to `rules.check_tests`; `split_lists` uses `trace.requirement_of` (today it raises `TypeError` on a vitest title); `repair.py:136` and `wrong.py:96` use `testrun.protected`; `select.touched_functions` uses `adapter.owners` so two zod tasks can both be selected; `verify.py:136` skips semantic checks when the adapter opts out. | `stages/{testgen,repair,harden,wrong,select}.py`, `verify.py`, `cmd_select`, new `tests/test_seams_back.py` |
| Z4 Prompts and config | Eight files under `factory/prompts/vitest/` (propose, spec, solve, testgen, repair, repair_tests, harden, wrong). Full `targets/zod/factory.toml`: Sonnet writers, `[budget] usd = 27`, `[propose] count = 15, rounds = 4, excluded = ["between"]`, `[novelty] upstream = "colinhacks/zod"`, `[solve] max_superseded = 0`, `[select] tasks = 2`. `pyproject.toml` ships `prompts/*/*.md`. `make verify-zod`. Scripted replies built from the fixture. A click-identity test: each root prompt template must regex-match a committed `cache/llm` entry of its role. | `factory/prompts/vitest/*`, `targets/zod/factory.toml`, `pyproject.toml`, `Makefile`, `tests/fixtures/zod_task/scripted_replies.json`, new `tests/test_prompts.py` |

Scope cuts for zod, stated in the README: NEW and PRESERVED requirements only; syntactic TypeScript mutants only (no semantic mutants); G8 to G12 not run; target is L4.

### Docs lane (commits to `main` now, no staleness)

- `scripts/results_table.py` renders the README results table (task, target mistake, test count, mutation score, G8) and a variation map from `reports/selection.json`; a new test in `tests/test_readme.py` pins it to the evidence, the same way `test_the_model_table_matches_the_cost_log` pins the cost table.
- README first screen: the one command, the PASS line, run time, the results table, yield and cost per shipped task.
- Fix the stale statements: `README.md:48,52-56`, `TECHNICAL.md:121-123`, `docs/DEMO_SCRIPT.md:29,46,48`, `HANDOFF.md:15,86`, `STATUS.md:47-48` (add `--evidence-dir build/...` so `certify` cannot dirty committed evidence). Every number needs a `docs/numbers.json` source; `AGENTS.md` has zero spare lines, so edit in place.
- `.github/workflows/verify.yml`: ubuntu-latest, Python 3.12, `fetch-depth: 0`, `make install && make check && make verify`; a second job for `make verify-zod` once it exists.
- `scripts/harbor_matrix.sh`: runs the organisers' two exact `harbor run` commands per task into `output/harbor_runs/<task>/<agent>/` so the raw `result.json` and verifier logs can be committed.
- Stretch: `scripts/realism_links.py` links each task to the closest open click issue, only where a real match exists.

### People

- **Operator:** owns the Mac, merges lanes, starts and watches the runs.
- **Media:** drafts the video from `docs/DEMO_SCRIPT.md` and the deck from `docs/DECK_OUTLINE.md` on the organisers' template today; final numbers go in on 6 Dec.
- **Judge:** reads the five `instruction.md` files, runs the secret-history grep from `HUMAN_TODO.md`, and on 6 Dec runs a fresh clone on a clean machine.

## Phase 2: streaming merges and the early zod train

**Merging.** Each lane merges into `v2` the moment its diff is reviewed and its own tests are green; the integrator runs `make check` on the Mac after each merge (about 2.5 minutes). Priority order when several are ready: K1, K2, Z2, Z3, Z1, Z4, then K3, K4, K5.

**Zod train, starts as soon as K1, K2 and Z1-Z4 are in** (K2 first because it changes `test.sh`, which zod packages also get):
1. Rung 1: `factory generate --scripted ../../tests/fixtures/zod_task/scripted_replies.json --tasks 1` in `targets/zod/` (45 to 70 min, free). Sample `docker stats` to measure one zod container.
2. Rung 2: one live smoke run with `FACTORY_BUDGET_USD=5` and `FACTORY_STOP_AT` at plus 90 minutes. Fix what it finds; its replies are cached, so the real run continues from them.
3. Rung 3, the real run: from a pinned checkout so later merges cannot change code under a running process: `git worktree add ../zod-run <commit>`, then `factory generate --tasks 2` in its `targets/zod/`, `FACTORY_STOP_AT` = 07:00 on 6 Dec. Do not interrupt it: an interrupted run ships nothing. When it ends, commit its output on branch `zod-run`.

**Click lanes keep landing** while the zod train runs. Smoke one calibration trial per agent and one red-team call on a `build/` copy before the freeze.

**Code freeze at 23:30.** A lane that is not green is not merged. Drop order if time is short: realism links, `_g9_step` (keep the independence report), K4.

## Phase 3: overnight runs on the Mac

**Click, starts at the freeze (4 workers, not 5: batch boundaries decide where the recorded run stops):**

| Step | Command | Key | Minutes |
|---|---|---|---|
| 1 | `factory generate --tasks 5 --candidates-from reports/selection.json --reports-dir reports/rebuild`, commit | Anthropic (`_g9_step` calls only) | 120 to 210 |
| 2 | Per task, `factory exploits` then `factory redteam` (that order within a task, because both rewrite `G10.json`); run two or three tasks side by side | OpenAI for red team | 10 to 15 |
| 3 | `factory calibrate --agent claude-code:<model> --agent codex:<model> --attempts 1`, two or three tasks side by side as separate processes; commit `G11.json` | both | 60 to 90 |
| 4 | `factory report`, `scripts/harbor_matrix.sh` (two tasks at a time), commit | none | 15 |
| 5 | `env -u ANTHROPIC_API_KEY -u OPENAI_API_KEY FACTORY_REPLAY=1 make verify`, once | none | 40 |
| 6 | Only if step 5 is done before 07:30: repeat step 3 with `--attempts 3` for the full pass@k badge (a rerun replaces the one-attempt record) | both | 120 to 240 |

The fresh-clone proof is not repeated on the Mac: the GitHub Actions job runs `make verify` on a clean Linux runner, and the judge repeats it on a clean machine in Phase 4.

**Zod, already running since about 21:00:** workers = 2 only if the measured container peak leaves 1.5 GB of slack next to click's four; otherwise 1. When the run ends and `v2` is frozen: merge branch `zod-run` into `v2` (it only adds files under `targets/zod/`), re-run `factory validate ... --gates G1,G2,G3,G4,G5,G6,G7` and `factory certify` for each zod task on the frozen tree (no model, about 30 to 60 minutes) so the committed certificates carry the final source hash, then `make verify-zod`.

**Spend caps:** Anthropic 27 zod, 3 click repair, 6 calibration, the rest slack. OpenAI 2 red team, 9 codex calibration, the rest slack.

## Phase 4 and 5: decide, document, submit

**Decision at 08:00, in this order:**
1. Rebuild gives the same five tasks at L5 or better: merge `v2` to `main`.
2. Rebuild regresses: re-run step 1 under `FACTORY_REPLAY=1` with `_g9_step` off (pure replay, no spend).
3. Still wrong: keep the v1 packages on `v2` code and run `factory g8` per task. The instructions are unchanged, so it replays from cache and restores L5 for free. Zod does not depend on the click rebuild.
4. Anything worse: submit `submit-v1` plus the docs lane.

**Zod fallbacks:** two live tasks, else one (`--expect 1`, say the goal was two), else the fixture re-certified and labelled hand-written, with the live run's funnel and rejections committed. The README never says "any repository" or "language-agnostic" and never gives a combined task count.

**Then:**
- Docs lane writes final numbers; `make check` green; CI green on `main`.
- Judge runs `make pipeline TARGET=verify` from a fresh clone on a clean machine.
- Media records the final video (live verify, a cheat scoring 0, a wrong patch caught, the zod run, which parts replay from cache) and exports the deck.
- Make the repo public after the secret grep is clean; fill the dashboard: brief, technologies, repo link, video link, deck.
- `make reproduce` (7 to 8 hours) starts only once the Mac is idle and is cited only if it finishes; otherwise it is finale work, with the G9 spec-writer fix and three-model comparison.

## Verification

- `make check` green on `v2` after every merge and on `main` at the end.
- Exploit tests: each defence has a test that only it stops, including the new `reward.json` one.
- Click identity: `tests/test_prompts.py` passes, and the rebuild's step 1 makes no paid call outside `_g9_step` (check `reports/rebuild/cost.jsonl` roles).
- `FACTORY_VERIFY: PASS tasks=5 min_level=L5` with both keys unset, in the repo and in a fresh clone.
- `make verify-zod` prints `PASS tasks=2 min_level=L4`; each zod certificate says `generated_by` live.
- `G10.json` shows 13 static exploits at 0.0 and an adaptive record with three attempts; `G11.json` has rewards for two real agents (one attempt each at minimum, three if step 6 ran).
- GitHub Actions run is green; `python scripts/check_docs.py` passes.
- Dashboard shows the submission with a public repo link that opens logged out.

## Phase 0 contract, as built on `v2`

- `factory.prompts.path(adapter, name) -> Path`: `prompts/<adapter.PROMPT_VARIANT>/<name>.md` when that file exists, else `prompts/<name>.md`.
- `factory.testrun` getters, each reading an optional adapter constant: `source_suffix(adapter)` (`SOURCE_SUFFIX`, default `.py`); `module_files(adapter, paths)` (the adapter's `module_files(paths)` hook when it has one, else the paths under `SOURCE_DIR` that end in `source_suffix`); `code_fence(adapter)` (`CODE_FENCE`, `python`); `source_limit(adapter)` (`SOURCE_LIMIT`, 60000); `doc_suffixes(adapter)` (`DOC_SUFFIXES`, `.md .rst .txt .py`, the filter `mine.docs_index` uses today); `text_suffixes(adapter)` (`TEXT_SUFFIXES`, `.py .md .rst .txt .toml .cfg`, the filter novelty uses today); `solve_targets(adapter)` (`SOLVE_TARGETS`, empty).
- `factory.environment.docker_run(args, *, timeout, input=None) -> subprocess.CompletedProcess` (text, decode errors replaced) runs `docker run --name factory-<12 hex> [--memory M] <args>`. `M` is `[docker] memory` from the `factory.toml` found from the working directory upward, the way the CLI finds its root. Past `timeout` seconds it runs `docker kill` and `docker rm -f` and returns code 124 with the output so far. `tests/test_environment.py` proves the kill and removal.
- `factory/stages/generate.py` passes `adapter=` to `select.run`, `mine.symbols`, `mine.docs_index` and `novelty.judge`. Each takes it as an optional keyword, unused until its lane uses it. It skips `semantic.make` when `adapter.SEMANTIC_MUTANTS` is False and the G8 step when `adapter.INDEPENDENT_SOLVER` is False (both default True).
- `tests/test_cli.py`: no adapter module name (`click`, `zod`) appears in pipeline code outside `factory/adapters/`.

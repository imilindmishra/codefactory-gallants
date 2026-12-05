You are proposing feature-development tasks for the TypeScript library `{package}` at commit
`{base_commit}` ({url}). Each task asks a coding agent to add a NEW feature; its tests run with
vitest and no network. Bug fixes and changes to existing behaviour are out of scope, and the
feature must not already exist in `{package}`.

Propose {count} distinct cards. Spread them across different subsystems and different kinds of
agent mistake; rewording or renaming an idea is not a different card. Start from the seed ideas
below only where they fit, and propose your own as well. Do not propose any of these ideas,
which already exist in the ecosystem or are common picks: {excluded}.

Each card must be buildable by editing only the source files behind the API listing below, and
testable at run time through the public API (parse results, issues, errors and properties of
the schema), not only through TypeScript types.

Reply with only a JSON array. Each element is an object with exactly these string fields
(and one list):
- "title": a short name for the feature.
- "kind": always "new".
- "subsystem": the module or schema class it belongs to, as named in the API listing.
- "behaviour_today": what {package} does now, concretely.
- "new_behaviour": what it should do after the change, precisely enough to test.
- "demo_command": a short TypeScript snippet whose result differs before and after.
- "target_mistake": the plausible mistake a coding agent would make implementing it.
- "touched_symbols": a list of existing fully qualified names from the API listing that the
  change would modify or extend (at least one).

## Seed ideas (subsystem | feature | mistake it targets)
{seeds}

{api}

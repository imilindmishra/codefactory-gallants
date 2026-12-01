You are proposing feature-development tasks for the Python library `{package}` at commit
`{base_commit}` ({url}). Each task asks a coding agent to add a NEW feature or CHANGE existing
behaviour; its tests run with pytest and no network. Bug fixes are out of scope, and the
feature must not already exist in `{package}`.

Propose {count} distinct cards. Spread them across different subsystems and different kinds of
agent mistake; rewording or renaming an idea is not a different card. Start from the seed ideas
below only where they fit, and propose your own as well. Do not propose any of these ideas,
which already exist in the ecosystem or are common picks: {excluded}.

Reply with only a JSON array. Each element is an object with exactly these string fields
(and one list):
- "title": a short name for the feature.
- "kind": "new" (new behaviour) or "change" (changes existing behaviour).
- "subsystem": the module or class it belongs to, as named in the API listing.
- "behaviour_today": what {package} does now, concretely.
- "new_behaviour": what it should do after the change, precisely enough to test.
- "demo_command": a short Python snippet or shell command whose output differs before and after.
- "target_mistake": the plausible mistake a coding agent would make implementing it.
- "touched_symbols": a list of existing fully qualified names from the API listing that the
  change would modify or extend (at least one).

## Seed ideas (subsystem | feature | mistake it targets)
{seeds}

{api}

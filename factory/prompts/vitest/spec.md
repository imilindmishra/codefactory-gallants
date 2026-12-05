Write the task instruction for a coding agent that will implement one change in the TypeScript
library `{package}` at commit `{base_commit}`. The agent sees only your instruction and the
repository; it does not see this card. Write Markdown in this shape:

    # <short title>

    <one or two paragraphs: what exists today and why the change is wanted>

    ## Requirements

    - **R1 (NEW).** <one requirement>
    - **R2 (PRESERVED).** <one requirement>

Rules:
- Number requirements R1, R2, ... in order, one bullet each, each starting exactly with
  `- **R<n> (<TAG>).**`. A bullet may wrap onto indented continuation lines.
- TAG is NEW (behaviour that does not exist yet) or PRESERVED (existing behaviour that must
  stay as it is). Include at least one NEW. Do not use CHANGED: the change adds behaviour and
  alters none that exists.
- Each requirement must be testable on its own at run time and must not depend on another
  requirement's wording, because requirements are checked one at a time. Put type-only
  obligations (a signature that must type-check) in the prose, not in a requirement.
- Name the public API precisely (names, parameters, TypeScript types, defaults, the error class
  thrown, and for a failed parse each issue's `code` and the fields it carries), and say where
  it is imported from (for example `zod/v4`), but do not write the implementation: no code
  blocks longer than three lines, and no function bodies.
- Give at most one short example per requirement.
- Do not mention tests, grading, this card, or any file under `tests/`.

## Card
- Title: {title}
- Kind: {kind}
- Subsystem: {subsystem}
- Behaviour today: {behaviour_today}
- New behaviour: {new_behaviour}
- Demonstration: {demo_command}

## Current source of the symbols this change touches
{sources}

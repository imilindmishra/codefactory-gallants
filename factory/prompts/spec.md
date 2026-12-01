Write the task instruction for a coding agent that will implement one change in the Python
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
- TAG is NEW (behaviour that does not exist yet), CHANGED (existing behaviour that must now
  differ) or PRESERVED (existing behaviour that must stay as it is). Include at least one NEW.
- Each requirement must be testable on its own and must not depend on another requirement's
  wording, because requirements are checked one at a time.
- Name the public API precisely (names, parameters, types, defaults, error types and where
  messages go: stdout or stderr), but do not write the implementation: no code blocks longer
  than three lines, and no function bodies.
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

Below is a correct implementation of a change to the Python library `{package}`, and the
instruction it implements. Write a plausible WRONG variant: the kind of mistake a capable
coding agent could make, that violates requirement {rid} and nothing else. Every other
requirement must still hold, and nothing outside this change may break. It must be a partial
implementation, not a stub: it is graded by the feature tests, and it must pass every case of
at least one test of requirement {rid} while failing at least one other. A no-op, a deleted
feature, `raise NotImplementedError` or a constant return value is rejected.

Requirement to violate:
{requirement}

Reply with edit blocks against the files shown, only:

FILE: <path relative to the repository root>
<<<<<<< SEARCH
<exact lines from the current file>
=======
<replacement lines>
>>>>>>> REPLACE

## Instruction
{instruction}

## The correct implementation (changed files)
{sources}

Below is a correct implementation of a change to the Python library `{package}`, and the
instruction it implements. Write {count} semantic mutants of it: small changes to the lines the
change adds, each one a believable mistake that changes observable behaviour the instruction
specifies (an off-by-one in a boundary, a dropped edge case, the wrong one of two similar
calls, an inverted condition hidden in logic, a mishandled empty input). They test whether the
task's tests notice. Do not write syntax errors, no-ops, deleted features, renamed public names
or changes to comments and docstrings. Each mutant edits one file only.

Reply with each mutant as a header line followed by its edit blocks, nothing else:

MUTANT: <one line: what it gets wrong>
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

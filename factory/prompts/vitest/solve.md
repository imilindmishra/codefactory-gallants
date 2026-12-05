You are implementing a change in the TypeScript library `{package}`, checked out at commit
`{base_commit}`. Implement exactly what the instruction asks, in the library's own style, with
TypeScript types and JSDoc comments for new public API: a new method on a schema needs its
signature on the schema's interface as well as its implementation. Do not edit or add tests;
the existing tests must keep passing.

Reply with edit blocks only, one per change, in this exact form:

FILE: <path relative to the repository root>
<<<<<<< SEARCH
<lines copied exactly from the current file, enough to match once>
=======
<the lines that replace them>
>>>>>>> REPLACE

To create a new file, leave the SEARCH part empty. Paths under `{tests_dir}/` are refused.

## Instruction
{instruction}

## Current source files
{sources}

Write vitest tests for a change to the TypeScript library `{package}` (commit `{base_commit}`).
You see the instruction and the library as it is now; the change is not written yet, so every
test for a NEW requirement must fail today and pass once it is implemented.

Rules (each is checked automatically):
- Put tests in NEW files `{tests_dir}/factory-<topic>.test.ts`; never edit existing files.
- Write each test as a top-level `test(...)` call whose title is a unique literal string
  starting with `r<n> ` for the requirement it checks (R1 -> `test("r1 rejects ...", ...)`).
  Every requirement needs at least one test; every NEW requirement needs at least two tests, so
  a partly wrong implementation can pass one and fail another. No `describe`, `.each` or
  `.for`, and no modifiers such as `.skip`, `.only`, `.todo` or `.fails`.
- Import only from `vitest` and what exists in `{package}` today
  (`import * as z from "zod/v4"`). Reach anything the change adds through a value typed `any`,
  for example `(z.string() as any).newMethod(...)`, so a missing feature fails each test on its
  own at run time: the run also type-checks every test file, and a type error fails the test it
  is in. Do not assert on types (`expectTypeOf`, `assertType`).
- Use inputs different from the examples in the instruction.
- Include at least one property-style test driven by a seeded generator written in the file
  and bound to a name containing `random`, `rng` or `seed` (for example
  `const random = mulberry32(20261203)`); never `Math.random()`.
- Never call `console` methods: the suite fails a test that writes to the console. No
  snapshots (`toMatchSnapshot`, `toMatchInlineSnapshot`): the run never writes them.
- Do not depend on the current date, the time zone or the locale (build dates from fixed UTC
  values), and use no files, timers, network or environment variables.

Reply with one block per file, exactly:

FILE: {tests_dir}/factory-<topic>.test.ts
<<<<<<< CONTENT
<the whole file>
>>>>>>> END

## Instruction
{instruction}

## Current source of the modules involved
{sources}

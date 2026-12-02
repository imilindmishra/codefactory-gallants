# Add `between(min, max)` to Zod number schemas

Zod 4's classic API (`zod/v4`, source in `packages/zod/src/v4/classic/`) lets a number schema be
bounded with `.gte()` and `.lte()`, one bound at a time. Add a method that sets both bounds in
one call.

## Requirements

- **R1 (NEW).** `z.number().between(min, max)` returns a number schema that accepts exactly the
  numbers `n` with `min <= n <= max` (both bounds inclusive). A number below `min` fails with
  one issue whose `code` is `"too_small"` (with `minimum: min` and `inclusive: true`); a number
  above `max` fails with one issue whose `code` is `"too_big"` (with `maximum: max` and
  `inclusive: true`). For example, `z.number().between(0, 10)` accepts `0`, `5.5` and `10`,
  and rejects `-1` and `10.5`.
- **R2 (NEW).** When `min` is greater than `max`, calling `between` throws a `RangeError`
  immediately, before any value is parsed: `z.number().between(3, 1)` throws.
- **R3 (NEW).** `min` equal to `max` is allowed and accepts only that number:
  `z.number().between(2, 2)` accepts `2` and rejects `1.9` and `2.1`.
- **R4 (NEW).** The schema's `minValue` and `maxValue` report the two bounds, as they do for
  `.gte()` and `.lte()`: `z.number().between(-1, 8)` has `minValue` `-1` and `maxValue` `8`.
- **R5 (PRESERVED).** `.gte()`, `.lte()`, `.min()` and `.max()` behave as before, and every
  existing test still passes.

`between` is a method of number schemas like `.gte()`; give it a TypeScript signature on the
number schema interface so `z.number().between(0, 1)` type-checks.

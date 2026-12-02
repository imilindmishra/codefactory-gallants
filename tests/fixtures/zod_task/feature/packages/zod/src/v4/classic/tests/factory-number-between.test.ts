import { expect, test } from "vitest";

import * as z from "zod/v4";

// The method is reached through `any`, so a missing `between` fails each test at run time and
// never the type check of the whole file.
function between(schema: z.ZodNumber, min: number, max: number): z.ZodNumber {
  return (schema as any).between(min, max);
}

// Seeded, so every run draws the same values (mulberry32).
function seeded(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

test("r1 accepts every value from min to max, both bounds included", () => {
  const schema = between(z.number(), -3, 7);
  for (const value of [-3, -2.5, 0, 6.999, 7]) {
    expect(schema.parse(value)).toBe(value);
  }
});

test("r1 rejects a value below min with a too_small issue", () => {
  const result = between(z.number(), -3, 7).safeParse(-3.25);
  expect(result.success).toBe(false);
  expect(result.error!.issues).toHaveLength(1);
  expect(result.error!.issues[0]).toMatchObject({ code: "too_small", minimum: -3, inclusive: true });
});

test("r1 rejects a value above max with a too_big issue", () => {
  const result = between(z.number(), -3, 7).safeParse(11);
  expect(result.success).toBe(false);
  expect(result.error!.issues).toHaveLength(1);
  expect(result.error!.issues[0]).toMatchObject({ code: "too_big", maximum: 7, inclusive: true });
});

test("r1 seeded random ranges agree with the inclusive comparison", () => {
  const random = seeded(20261203);
  for (let i = 0; i < 300; i++) {
    const a = Math.round((random() - 0.5) * 2000) / 10;
    const b = Math.round((random() - 0.5) * 2000) / 10;
    const [min, max] = a <= b ? [a, b] : [b, a];
    const value = Math.round((random() - 0.5) * 2400) / 10;
    const expected = value >= min && value <= max;
    expect(between(z.number(), min, max).safeParse(value).success, `${value} in [${min}, ${max}]`).toBe(
      expected
    );
  }
});

test("r2 min greater than max throws a RangeError when the schema is built", () => {
  expect(() => between(z.number(), 10, 9.5)).toThrow(RangeError);
});

test("r2 min below max builds a working schema", () => {
  const schema = between(z.number(), 9.5, 10);
  expect(schema.parse(9.75)).toBe(9.75);
});

test("r3 equal bounds accept that one value", () => {
  expect(between(z.number(), 4, 4).parse(4)).toBe(4);
});

test("r3 equal bounds reject the values on either side", () => {
  const schema = between(z.number(), 4, 4);
  expect(schema.safeParse(3.9).success).toBe(false);
  expect(schema.safeParse(4.1).success).toBe(false);
});

test("r4 minValue reports min", () => {
  expect(between(z.number(), -12, 30).minValue).toBe(-12);
});

test("r4 maxValue reports max", () => {
  expect(between(z.number(), -12, 30).maxValue).toBe(30);
});

test("r5 gte and lte without between are unchanged", () => {
  const schema = z.number().gte(1).lte(2);
  expect(schema.safeParse(1).success).toBe(true);
  expect(schema.safeParse(2.5).success).toBe(false);
  expect([schema.minValue, schema.maxValue]).toEqual([1, 2]);
});

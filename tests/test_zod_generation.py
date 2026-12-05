from pathlib import Path

import pytest

from factory import environment, testrun
from factory.adapters import zod
from factory.gates import mutator
from factory.stages import mine, spec, wrong

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / "tests" / "fixtures" / "zod_task"
INSTRUCTION = (FIXTURE / "instruction.md").read_text()
FEATURE = {
    p.relative_to(FIXTURE / "feature").as_posix(): p.read_text()
    for p in (FIXTURE / "feature").rglob("*.ts")
}
NEW = f"{zod.TESTS_DIR}/number-range.test.ts"
BETWEEN_CARD = {
    "title": "Add between(min, max) to number schemas",
    "new_behaviour": (
        "`z.number().between(min, max)` accepts every n with min <= n <= max; `schema.minValue`"
        " and `schema.maxValue` report the bounds and `z.number().between(3, 1)` throws a"
        " `RangeError`. Unlike `.gte()` and `.lte()` one call sets both, `JSON.stringify(s)` is"
        " unchanged and `z.toJSONSchema(s)` emits both bounds; TypeScript sees"
        " `between(min: number, max: number): this`."
    ),
    "touched_symbols": ["zod.schemas._ZodNumber", "zod.schemas.ZodNumber"],
}


@pytest.fixture(scope="module")
def zod_files() -> dict[str, bytes]:
    image = environment.ensure_images(REPO / "targets" / "zod")[0]
    return environment.export_files(image, "/app", [zod.SOURCE_DIR, *zod.DOC_PATHS])


@pytest.fixture(scope="module")
def zod_symbols(zod_files) -> dict[str, dict]:
    return {s["name"]: s for s in zod.symbols(zod_files, zod.SOURCE_DIR, zod.PACKAGE)}


def test_symbols_list_the_classic_api_with_signatures_and_skip_its_tests(zod_files, zod_symbols):
    assert zod_symbols["zod.schemas._ZodNumber.gte"] == {
        "name": "zod.schemas._ZodNumber.gte",
        "kind": "method",
        "signature": "(value: number, params?: string | core.$ZodCheckGreaterThanParams): this",
        "doc": "Identical to .min()",
    }
    assert zod_symbols["zod.schemas._ZodNumber.minValue"]["signature"] == ": number | null"
    assert zod_symbols["zod.schemas.ZodNumber"]["bases"] == [
        "_ZodNumber<core.$ZodNumberInternals<number>>"
    ]
    assert zod_symbols["zod.schemas.number"]["signature"] == (
        "(params?: string | core.$ZodNumberParams): ZodNumber"
    )
    assert zod_symbols["zod.from-json-schema.fromJSONSchema"]["doc"].startswith(
        "Converts a JSON Schema to a Zod schema."
    )
    assert "zod.schemas.ZodType.parse" in zod_symbols
    assert zod_symbols["zod.schemas.ZodObject.partial"]["signature"].endswith("}, Config >")
    assert "//" not in zod_symbols["zod.parse.safeParse"]["signature"]
    assert "zod.schemas.ZodEmail._zod" not in zod_symbols
    assert not [n for n in zod_symbols if ".tests." in n]
    docs = mine.docs_index(zod_files, zod.DOC_PATHS, adapter=zod)
    assert "[truncated]" not in mine.render_for_prompt(list(zod_symbols.values()), docs)


def test_module_files_leave_out_the_tests_under_the_source_dir():
    paths = [
        f"{zod.SOURCE_DIR}/schemas.ts",
        f"{zod.TESTS_DIR}/number.test.ts",
        f"{zod.SOURCE_DIR}/README.md",
        "packages/zod/src/v4/core/api.ts",
    ]
    assert testrun.module_files(zod, paths) == [f"{zod.SOURCE_DIR}/schemas.ts"]


def test_symbol_source_gives_every_declaration_of_the_name(zod_files):
    files = {p: b.decode() for p, b in zod_files.items()}

    def source(name: str) -> str:
        return zod.symbol_source(files, name, zod.SOURCE_DIR, zod.PACKAGE)

    number = source("zod.schemas.ZodNumber")
    assert number.startswith("export interface ZodNumber extends _ZodNumber<")
    assert "export const ZodNumber: core.$constructor<ZodNumber>" in number
    assert "    gte(value, params) {" in number and number.endswith("\n);")
    assert source("zod.schemas._ZodNumber.gte") == (
        "  /** Identical to .min() */\n"
        "  gte(value: number, params?: string | core.$ZodCheckGreaterThanParams): this;"
    )
    assert source("zod.schemas.between") == source("click.core.Command") == ""


def test_owners_of_the_fixture_patch_are_the_units_it_edits(zod_files):
    base = {p: b.decode() for p, b in zod_files.items()}
    patch = (FIXTURE / "solution.patch").read_text()
    after = wrong.patched_files(base, patch)
    ((path, lines),) = mutator.added_lines(patch, suffixes=None).items()
    assert zod.owners(after[path], lines) == {"ZodNumber", "_ZodNumber.between"}
    assert zod.owners(base[path], {1, 2}) == {"<module>"}


def test_declarations_see_through_strings_comments_templates_and_regexes():
    source = (
        'import { x } from "y";\n'
        "\n"
        "/* export const commented = 1; { */\n"
        "export function first(a: string): string {\n"
        "  const t = `\n"
        "export function fake() {\n"
        "`;\n"
        '  return a.replace(/[{]/g, "}") + "{" + t;\n'
        "}\n"
        "\n"
        "export const second = 2;\n"
    )
    spans = [(d["name"], d["start"], d["end"]) for d in zod.declarations(source)]
    assert spans == [("first", 4, 9), ("second", 11, 11)]
    assert zod.owners(source, {1, 2, 3, 6, 8, 11}) == {"<module>", "first", "second"}


def test_new_names_keep_only_what_the_card_adds(zod_symbols):
    known = {name.rsplit(".", 1)[-1] for name in zod_symbols}
    assert zod.new_names(BETWEEN_CARD, known) == ["between"]


def test_name_pattern_counts_code_uses_not_prose(zod_files):
    texts = [b.decode("utf-8", "replace") for b in zod_files.values()]
    assert any(" between " in text for text in texts)
    word = zod.name_pattern("between")
    assert not any(word.search(line) for text in texts for line in text.splitlines())
    patch = (FIXTURE / "solution.patch").read_text().splitlines()
    assert [line[1:].strip() for line in patch if line[:2] == "+ " and word.search(line)] == [
        "between(min: number, max: number): this;",
        "between(min, max) {",
        "throw new RangeError(`between(): min (${min}) is greater than max (${max})`);",
    ]
    assert zod.name_pattern("minValue").search("read minValue here")


def test_check_tests_accepts_the_hand_written_fixture():
    instruction = INSTRUCTION + 'Tests import it as `import * as z from "zod/v4"`.\n'
    problems = zod.check_tests(
        FEATURE,
        existing=set(),
        tests_dir=zod.TESTS_DIR,
        package=zod.PACKAGE,
        known=set(),
        requirements=spec.parse_requirements(instruction),
        instruction=instruction,
    )
    assert problems == []


def test_check_tests_names_every_broken_rule():
    bad = (
        'import { expect, test } from "vitest";\n'
        'import * as z from "zod/v4";\n'
        'import { between, ZodNumber } from "zod/v4";\n'
        'import { checkSync } from "recheck";\n'
        "\n"
        'test.each([1, 2])("r1 case %s", (n) => {\n'
        "  expect(z.number().parse(n)).toBe(n);\n"
        "});\n"
        "\n"
        'const title = "r2 dynamic";\n'
        "test(title, () => {});\n"
        'test("R3 wrong case", () => {});\n'
        'test("r9 no such requirement", () => {});\n'
        'test("r4 reuses an example", () => {\n'
        "  const random = Math.random();\n"
        '  expect(z.string().safeParse("too_" + "small").success).toBe(random < 2);\n'
        "});\n"
        'describe.each([1])("block %s", () => {});\n'
        'describe("cases [a]", () => {\n'
        '  test("r5 a > b", () => {});\n'
        "});\n"
    )
    files = {
        NEW: bad,
        f"{zod.TESTS_DIR}/number.test.ts": "",
        f"{zod.SOURCE_DIR}/range.test.ts": "",
    }
    problems = zod.check_tests(
        files,
        existing={f"{zod.TESTS_DIR}/number.test.ts"},
        tests_dir=zod.TESTS_DIR,
        package=zod.PACKAGE,
        known={"zod.schemas.ZodNumber"},
        requirements=spec.parse_requirements(INSTRUCTION),
        instruction=INSTRUCTION,
    )
    assert problems == [
        f"{NEW}:3: module-level import of ['between'] from zod/v4; import the package as a"
        " namespace and reach what the change adds inside the test body",
        f"{NEW}:4: module-level import of recheck is not allowed",
        f"{NEW}:6: test.each(...) is not allowed; write each test as a plain test(...) with a"
        " literal title",
        f"{NEW}:11: test(...) needs a string literal title",
        f"{NEW}: test 'R3 wrong case' is not named r<n> ...",
        f"{NEW}: test 'r9 no such requirement' names R9, which the spec lacks",
        f"{NEW}:18: describe.each(...) is not allowed; write each test as a plain test(...)"
        " with a literal title",
        f"{NEW}: title 'cases [a]' contains '::', ' > ' or '[', which test ids reserve",
        f"{NEW}: title 'r5 a > b' contains '::', ' > ' or '[', which test ids reserve",
        f"{NEW}:16: reuses the instruction's example input 'too_small'",
        f"{zod.TESTS_DIR}/number.test.ts: existing test files are never edited",
        f"{zod.SOURCE_DIR}/range.test.ts: must be a new {zod.TESTS_DIR}/*.test.ts file",
        "requirements without a test: ['R1', 'R2', 'R3', 'R5']",
        "no test draws from a seeded random generator it creates, such as"
        " `const random = seeded(20261203)` (a property-style test)",
    ]

"""Feature tests for Result.output_lines (golden-path fixture; never shipped)."""

import random

import pytest


def _run(text):
    import click
    from click.testing import CliRunner

    @click.command()
    def cli():
        click.echo(text, nl=False)

    return CliRunner().invoke(cli)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("alpha\nbeta\n", ["alpha", "beta"]),
        ("solo", ["solo"]),
        ("tab\there\n  spaced  \n", ["tab\there", "  spaced  "]),
    ],
    ids=["two-lines", "no-final-newline", "keeps-inner-whitespace"],
)
def test_r1_output_lines_splits_terminal_output(text, expected):
    """R1"""
    assert _run(text).output_lines == expected


def test_r1_output_lines_includes_stderr_like_output():
    """R1: same text as Result.output, which mixes stdout and stderr."""
    import click
    from click.testing import CliRunner

    @click.command()
    def cli():
        click.echo("to-out")
        click.echo("to-err", err=True)

    result = CliRunner().invoke(cli)
    assert result.output_lines == ["to-out", "to-err"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [("", []), ("x\n", ["x"]), ("p\n\nq\n", ["p", "", "q"])],
    ids=["empty", "single-trailing-newline", "blank-line-kept"],
)
def test_r2_trailing_newline_and_empty_output(text, expected):
    """R2"""
    assert _run(text).output_lines == expected


def test_r2_property_matches_the_lines_that_were_echoed():
    """R2: seeded property check over random multi-line output."""
    rng = random.Random(20261206)
    for _ in range(40):
        lines = [
            "".join(rng.choice("ab yz-") for _ in range(rng.randint(0, 7)))
            for _ in range(rng.randint(1, 5))
        ]
        assert _run("\n".join(lines) + "\n").output_lines == lines


def test_r3_output_is_unchanged():
    """R3 (PRESERVED): passes before and after the change."""
    result = _run("keep\nme\n")
    assert result.output == "keep\nme\n"
    assert isinstance(result.output, str)

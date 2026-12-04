import random

import pytest

import click
from click.testing import CliRunner
from click.testing import Result


def make_result(stdout=b"", stderr=b"", output=None):
    if output is None:
        output = stdout + stderr
    return Result(
        runner=CliRunner(),
        stdout_bytes=stdout,
        stderr_bytes=stderr,
        output_bytes=output,
        return_value=None,
        exit_code=0,
        exception=None,
    )


PROPS = ["output_lines", "stdout_lines", "stderr_lines"]


def make_all_same(data):
    # same bytes in every stream
    return make_result(stdout=data, stderr=data, output=data)


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"x\ny\nz\n", ["x", "y", "z"]),
        (b"only\n", ["only"]),
        (b"no newline at end", ["no newline at end"]),
    ],
    ids=["three", "single", "no-trailing-newline"],
)
def test_r1_output_lines_basic(data, expected):
    r = make_result(output=data)
    assert r.output_lines == expected
    assert isinstance(r.output_lines, list)


def test_r1_output_lines_uses_combined_stream_and_is_read_only():
    r = make_result(stdout=b"o\n", stderr=b"e\n", output=b"e\no\n")
    assert r.output_lines == ["e", "o"]
    with pytest.raises(AttributeError):
        r.output_lines = ["x"]  # type: ignore[misc]


def test_r1_output_lines_from_invoke():
    @click.command()
    def cli():
        click.echo("first")
        click.echo("second", err=True)
        click.echo("third")

    r = CliRunner().invoke(cli, [])
    assert r.output_lines == ["first", "second", "third"]


@pytest.mark.parametrize(
    ("data", "expected"),
    [(b"p\nq\n", ["p", "q"]), (b"solo", ["solo"])],
    ids=["two", "no-newline"],
)
def test_r2_stdout_lines_basic(data, expected):
    r = make_result(stdout=data, stderr=b"ignored\n", output=b"zzz\n")
    assert r.stdout_lines == expected
    assert isinstance(r.stdout_lines, list)


def test_r2_stdout_lines_excludes_stderr_from_invoke():
    @click.command()
    def cli():
        click.echo("out1")
        click.echo("err1", err=True)
        click.echo("out2")

    r = CliRunner().invoke(cli, [])
    assert r.stdout_lines == ["out1", "out2"]
    assert r.output_lines == ["out1", "err1", "out2"]


def test_r2_stdout_lines_read_only():
    r = make_result(stdout=b"q\n")
    assert r.stdout_lines == ["q"]
    with pytest.raises(AttributeError):
        r.stdout_lines = []  # type: ignore[misc]


@pytest.mark.parametrize(
    ("data", "expected"),
    [(b"e1\ne2\ne3\n", ["e1", "e2", "e3"]), (b"tail", ["tail"])],
    ids=["three", "no-newline"],
)
def test_r3_stderr_lines_basic(data, expected):
    r = make_result(stdout=b"ignored\n", stderr=data, output=b"zzz\n")
    assert r.stderr_lines == expected
    assert isinstance(r.stderr_lines, list)


def test_r3_stderr_lines_excludes_stdout_from_invoke():
    @click.command()
    def cli():
        click.echo("out1")
        click.echo("err1", err=True)
        click.echo("err2", err=True)

    r = CliRunner().invoke(cli, [])
    assert r.stderr_lines == ["err1", "err2"]


def test_r3_stderr_lines_read_only():
    r = make_result(stderr=b"q\n")
    assert r.stderr_lines == ["q"]
    with pytest.raises(AttributeError):
        r.stderr_lines = []  # type: ignore[misc]


@pytest.mark.parametrize(
    "prop", PROPS, ids=["combined-prop", "std-out-prop", "err-stream-prop"]
)
@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"k\n\n", ["k", ""]),
        (b"\n\n", ["", ""]),
        (b"\n\n\n", ["", "", ""]),
        (b"k\n\n\n", ["k", "", ""]),
    ],
    ids=["k-blank", "two-newlines", "three-newlines", "k-two-blanks"],
)
def test_r4_only_one_trailing_empty_dropped(prop, data, expected):
    r = make_all_same(data)
    assert getattr(r, prop) == expected


@pytest.mark.parametrize(
    "prop", PROPS, ids=["combined-prop", "std-out-prop", "err-stream-prop"]
)
def test_r4_single_newline_gives_one_empty_line(prop):
    r = make_all_same(b"\n")
    assert getattr(r, prop) == [""]


@pytest.mark.parametrize(
    "prop", PROPS, ids=["combined-prop", "std-out-prop", "err-stream-prop"]
)
def test_r5_empty_text_gives_empty_list(prop):
    r = make_result(stdout=b"", stderr=b"", output=b"")
    value = getattr(r, prop)
    assert value == []
    assert isinstance(value, list)


def test_r5_empty_invoke_has_no_lines():
    @click.command()
    def cli():
        pass

    r = CliRunner().invoke(cli, [])
    assert r.output_lines == []
    assert r.stdout_lines == []
    assert r.stderr_lines == []


@pytest.mark.parametrize(
    "prop", PROPS, ids=["combined-prop", "std-out-prop", "err-stream-prop"]
)
@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"x\n\ny\n", ["x", "", "y"]),
        (b"\nx\n", ["", "x"]),
        (b"m\n\n\nn", ["m", "", "", "n"]),
    ],
    ids=["middle", "leading", "double-middle"],
)
def test_r6_interior_blank_lines_preserved(prop, data, expected):
    r = make_all_same(data)
    assert getattr(r, prop) == expected


def test_r6_interior_blank_from_invoke():
    @click.command()
    def cli():
        click.echo("p\n\n\nq")

    r = CliRunner().invoke(cli, [])
    assert r.output_lines == ["p", "", "", "q"]
    assert r.stdout_lines == ["p", "", "", "q"]
    assert r.stderr_lines == []


@pytest.mark.parametrize(
    "prop", PROPS, ids=["combined-prop", "std-out-prop", "err-stream-prop"]
)
@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"x\r\ny\r\n", ["x", "y"]),
        (b"x\r\ny\r\nz\r\n", ["x", "y", "z"]),
        (b"x\r\n", ["x"]),
        (b"\r\n", [""]),
        (b"mixed\r\nends\n", ["mixed", "ends"]),
    ],
    ids=["two", "three", "one", "only-crlf", "mixed"],
)
def test_r7_crlf_normalised(prop, data, expected):
    r = make_all_same(data)
    value = getattr(r, prop)
    assert value == expected
    assert all(not line.endswith("\r") for line in value)


def test_r7_streams_independent_crlf():
    r = make_result(
        stdout=b"o1\r\no2\r\n", stderr=b"e1\r\n", output=b"o1\r\ne1\r\no2\r\n"
    )
    assert r.stdout_lines == ["o1", "o2"]
    assert r.stderr_lines == ["e1"]
    assert r.output_lines == ["o1", "e1", "o2"]


def test_r8_stderr_lines_propagates_error():
    class NoStderr(Result):
        @property
        def stderr(self):
            raise ValueError("stderr not separately captured here")

    r = NoStderr(
        runner=CliRunner(),
        stdout_bytes=b"a\n",
        stderr_bytes=b"",
        output_bytes=b"a\n",
        return_value=None,
        exit_code=0,
        exception=None,
    )
    with pytest.raises(ValueError) as excinfo:
        r.stderr
    with pytest.raises(ValueError) as excinfo2:
        r.stderr_lines
    assert type(excinfo2.value) is type(excinfo.value)
    assert str(excinfo2.value) == str(excinfo.value)


def test_r8_error_not_swallowed_other_properties_work():
    class NoStderr(Result):
        @property
        def stderr(self):
            raise ValueError("boom")

    r = NoStderr(
        runner=CliRunner(),
        stdout_bytes=b"s1\ns2\n",
        stderr_bytes=b"",
        output_bytes=b"s1\ns2\n",
        return_value=None,
        exit_code=0,
        exception=None,
    )
    assert r.stdout_lines == ["s1", "s2"]
    assert r.output_lines == ["s1", "s2"]
    with pytest.raises(ValueError, match="boom"):
        r.stderr_lines


def test_r9_string_properties_preserved():
    r = make_result(stdout=b"o\r\nx\r\n", stderr=b"e\r\n", output=b"o\r\ne\r\nx\r\n")
    assert r.stdout == "o\nx\n"
    assert r.stderr == "e\n"
    assert r.output == "o\ne\nx\n"
    assert isinstance(r.output, str)
    assert isinstance(r.stdout, str)
    assert isinstance(r.stderr, str)


def test_r9_bytes_properties_preserved():
    r = make_result(stdout=b"o\r\n", stderr=b"e\r\n", output=b"o\r\ne\r\n")
    assert r.stdout_bytes == b"o\r\n"
    assert r.stderr_bytes == b"e\r\n"
    assert r.output_bytes == b"o\r\ne\r\n"


def test_r9_invoke_strings_preserved():
    @click.command()
    def cli():
        click.echo("hello")
        click.echo("oops", err=True)

    r = CliRunner().invoke(cli, [])
    assert r.output == "hello\noops\n"
    assert r.stdout == "hello\n"
    assert r.stderr == "oops\n"
    assert r.stdout_bytes == b"hello\n"


@pytest.mark.parametrize("crlf", [True], ids=["crlf"])
def test_r7_property_random_lines_roundtrip(crlf):
    rng = random.Random(20240607)
    alphabet = "abcXYZ 019-_"
    eol = "\r\n" if crlf else "\n"
    for _ in range(200):
        n = rng.randint(1, 8)
        lines = [
            "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 5)))
            for _ in range(n)
        ]
        data = "".join(line + eol for line in lines).encode()
        r = make_result(stdout=data, stderr=data, output=data)
        assert r.output_lines == lines
        assert r.stdout_lines == lines
        assert r.stderr_lines == lines
        # lines agree with the str property
        text = r.output
        expected = text.split("\n")
        if expected and expected[-1] == "":
            expected.pop()
        assert r.output_lines == expected
        assert all("\r" not in line for line in r.output_lines)

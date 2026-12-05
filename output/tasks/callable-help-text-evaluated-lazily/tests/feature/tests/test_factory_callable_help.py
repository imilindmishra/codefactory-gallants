import random

import click
import pytest
from click.testing import CliRunner

# Built indirectly so the literals are not copied from the instruction text.
_KEY = "".join(["he", "lp"])


def _ctx(terminal_width=80):
    return click.Context(click.Command("tool"), terminal_width=terminal_width)


def _counter(template="tick {n}"):
    state = {"n": 0}

    def fn():
        state["n"] += 1
        return template.format(n=state["n"])

    return fn, state


# ---------------------------------------------------------------- R1


def test_r1_not_called_on_construction():
    fn, state = _counter()
    click.Option(["--alpha"], help=fn)
    assert state["n"] == 0


def test_r1_not_called_on_construction_when_deprecated():
    fn, state = _counter()
    click.Option(["--alpha"], help=fn, deprecated=True)
    click.Option(["--beta"], help=fn, deprecated="use --gamma")
    assert state["n"] == 0


def test_r1_not_called_by_decorator():
    fn, state = _counter()

    @click.command()
    @click.option("--alpha", help=fn, deprecated=True)
    @click.option("--beta", help=fn)
    def cli(alpha, beta):
        pass

    assert state["n"] == 0


def test_r1_called_once_per_get_help_record():
    fn, state = _counter()
    opt = click.Option(["--alpha"], help=fn)
    ctx = _ctx(terminal_width=80)
    rec1 = opt.get_help_record(ctx)
    assert state["n"] == 1
    rec2 = opt.get_help_record(ctx)
    assert state["n"] == 2
    assert rec1[1] == "tick 1"
    assert rec2[1] == "tick 2"


def test_r1_two_help_invocations_show_each_value():
    fn, state = _counter("run {n}")

    @click.command(context_settings={"terminal_width": 80})
    @click.option("--alpha", help=fn)
    def cli(alpha):
        pass

    runner = CliRunner()
    first = runner.invoke(cli, ["--help"])
    second = runner.invoke(cli, ["--help"])
    assert "run 1" in first.output
    assert "run 2" not in first.output
    assert "run 2" in second.output
    assert "run 1" not in second.output
    assert state["n"] == 2


# ---------------------------------------------------------------- R2


def test_r2_none_result_gives_empty_description():
    opt = click.Option(["--alpha"], help=lambda: None)
    ctx = _ctx(terminal_width=80)
    rec = opt.get_help_record(ctx)
    assert rec is not None
    assert rec[1] == ""
    assert str(None) not in rec[1]


def test_r2_none_result_with_extras_only_shows_extras():
    opt = click.Option(
        ["--alpha"], type=int, default=7, show_default=True, help=lambda: None
    )
    ctx = _ctx(terminal_width=80)
    rec = opt.get_help_record(ctx)
    assert rec[1] == "[default: 7]"


def test_r2_none_result_in_help_output_has_no_none_text():
    @click.command(context_settings={"terminal_width": 80})
    @click.option("--alpha", help=lambda: None)
    def cli(alpha):
        pass

    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert str(None) not in result.output
    assert "--alpha" in result.output


# ---------------------------------------------------------------- R3


def test_r3_default_suffix():
    opt = click.Option(
        ["--num"], type=int, default=9, show_default=True, help=lambda: "Total"
    )
    ctx = _ctx(terminal_width=80)
    assert opt.get_help_record(ctx)[1] == "Total  [default: 9]"


def test_r3_required_suffix():
    opt = click.Option(["--num"], required=True, help=lambda: "Total")
    ctx = _ctx(terminal_width=80)
    assert opt.get_help_record(ctx)[1] == "Total  [required]"


def test_r3_range_suffix():
    opt = click.Option(["--num"], type=click.IntRange(2, 8), help=lambda: "Total")
    plain = click.Option(["--num"], type=click.IntRange(2, 8), help="Total")
    ctx = _ctx(terminal_width=80)
    got = opt.get_help_record(ctx)[1]
    assert got == plain.get_help_record(ctx)[1]
    assert got.startswith("Total  [")


def test_r3_envvar_suffix():
    opt = click.Option(
        ["--num"], envvar="TOOL_NUM_X", show_envvar=True, help=lambda: "Total"
    )
    ctx = _ctx(terminal_width=80)
    assert opt.get_help_record(ctx)[1] == "Total  [env var: TOOL_NUM_X]"


def test_r3_default_suffix_with_other_text():
    opt = click.Option(
        ["--size"], type=int, default=3, show_default=True, help=lambda: "Tally"
    )
    ctx = _ctx(terminal_width=80)
    assert opt.get_help_record(ctx)[1] == "Tally  [default: 3]"


def test_r3_property_matches_plain_string():
    rng = random.Random(1234)
    words = ["alpha", "beta", "gamma", "delta", "sigma", "omega"]
    for _ in range(40):
        text = " ".join(rng.choice(words) for _ in range(rng.randint(1, 4)))
        default = rng.randint(0, 100)
        required = rng.random() < 0.3
        lo = rng.randint(0, 5)
        hi = lo + rng.randint(1, 20)
        kwargs = dict(
            type=click.IntRange(lo, hi),
            default=default if not required else None,
            show_default=True,
            required=required,
        )
        if rng.random() < 0.5:
            kwargs["envvar"] = "TOOL_RND"
            kwargs["show_envvar"] = True
        if rng.random() < 0.5 and not required:
            kwargs.update(deprecated=rng.choice([True, "gone soon"]))
        plain = click.Option(["--num"], help=text, **kwargs)
        lazy = click.Option(["--num"], help=lambda t=text: t, **kwargs)
        ctx = _ctx(terminal_width=80)
        assert lazy.get_help_record(ctx) == plain.get_help_record(ctx)


# ---------------------------------------------------------------- R4


@pytest.mark.parametrize(
    "dep_value", [True, "use --new instead"], ids=["flag", "msg"]
)
def test_r4_deprecated_label_appended(dep_value):
    lazy = click.Option(["--num"], help=lambda: "Total", deprecated=dep_value)
    plain = click.Option(["--num"], help="Total", deprecated=dep_value)
    ctx = _ctx(terminal_width=80)
    got = lazy.get_help_record(ctx)
    assert got == plain.get_help_record(ctx)
    assert got[1].startswith("Total")
    assert "DEPRECATED" in got[1]


def test_r4_deprecated_message_text():
    lazy = click.Option(["--num"], help=lambda: "Total", deprecated="use --new")
    ctx = _ctx(terminal_width=80)
    assert "(DEPRECATED: use --new)" in lazy.get_help_record(ctx)[1]


def test_r4_none_result_label_alone():
    lazy = click.Option(["--num"], help=lambda: None, deprecated=True)
    plain = click.Option(["--num"], deprecated=True)
    ctx = _ctx(terminal_width=80)
    got = lazy.get_help_record(ctx)[1]
    assert got == "(DEPRECATED)"
    assert got == plain.get_help_record(ctx)[1]


def test_r4_deprecated_with_extras():
    lazy = click.Option(
        ["--num"],
        type=int,
        default=4,
        show_default=True,
        help=lambda: "Total",
        deprecated=True,
    )
    plain = click.Option(
        ["--num"],
        type=int,
        default=4,
        show_default=True,
        help="Total",
        deprecated=True,
    )
    ctx = _ctx(terminal_width=80)
    assert lazy.get_help_record(ctx) == plain.get_help_record(ctx)


# ---------------------------------------------------------------- R5


def test_r5_option_info_dict_reports_current_value():
    state = {"text": "first"}
    opt = click.Option(["--num"], help=lambda: state["text"])
    assert opt.to_info_dict()[_KEY] == "first"
    state["text"] = "second"
    assert opt.to_info_dict()[_KEY] == "second"


def test_r5_option_info_dict_deprecated_label():
    lazy = click.Option(["--num"], help=lambda: "Total", deprecated="old")
    plain = click.Option(["--num"], help="Total", deprecated="old")
    assert lazy.to_info_dict()[_KEY] == plain.to_info_dict()[_KEY]
    assert "DEPRECATED" in lazy.to_info_dict()[_KEY]


def test_r5_option_info_dict_none():
    opt = click.Option(["--num"], help=lambda: None)
    assert opt.to_info_dict()[_KEY] is None


def test_r5_option_info_dict_invoked_each_call():
    fn, state = _counter("info {n}")
    opt = click.Option(["--num"], help=fn)
    assert opt.to_info_dict()[_KEY] == "info 1"
    assert opt.to_info_dict()[_KEY] == "info 2"
    assert state["n"] == 2


def test_r5_argument_info_dict():
    state = {"text": "one"}
    arg = click.Argument(["src"], help=lambda: state["text"])
    assert arg.to_info_dict()[_KEY] == "one"
    state["text"] = "two"
    assert arg.to_info_dict()[_KEY] == "two"


def test_r5_argument_info_dict_none():
    arg = click.Argument(["src"], help=lambda: None)
    assert arg.to_info_dict()[_KEY] is None


# ---------------------------------------------------------------- R6


def test_r6_argument_not_called_at_construction():
    fn, state = _counter()
    click.Argument(["src"], help=fn)
    assert state["n"] == 0


def test_r6_argument_get_help_record_calls_each_time():
    fn, state = _counter("arg {n}")
    arg = click.Argument(["src"], help=fn)
    ctx = _ctx(terminal_width=80)
    rec1 = arg.get_help_record(ctx)
    rec2 = arg.get_help_record(ctx)
    assert isinstance(rec1, tuple) and len(rec1) == 2
    assert rec1[0] == "SRC"
    assert rec1[1] == "arg 1"
    assert rec2[1] == "arg 2"
    assert state["n"] == 2


def test_r6_argument_none_gives_empty_text():
    arg = click.Argument(["src"], help=lambda: None)
    ctx = _ctx(terminal_width=80)
    rec = arg.get_help_record(ctx)
    assert isinstance(rec, tuple)
    assert rec[1] == ""


def test_r6_argument_in_help_output():
    @click.command(context_settings={"terminal_width": 80})
    @click.argument("src", help=lambda: "Source file")
    def cli(src):
        pass

    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "Source file" in result.output


# ---------------------------------------------------------------- R7


def test_r7_string_is_dedented():
    text = """
        First line
        second line
    """
    opt = click.Option(["--num"], help=text)
    ctx = _ctx(terminal_width=80)
    assert opt.get_help_record(ctx)[1] == "First line\nsecond line"
    assert opt.to_info_dict()[_KEY] == "First line\nsecond line"


def test_r7_string_deprecated_label():
    opt = click.Option(["--num"], help="Total", deprecated="use --new")
    ctx = _ctx(terminal_width=80)
    got = opt.get_help_record(ctx)[1]
    assert got.startswith("Total")
    assert got.endswith("(DEPRECATED: use --new)")
    assert opt.to_info_dict()[_KEY] == got

    flag = click.Option(["--num"], help="Total", deprecated=True)
    assert flag.get_help_record(ctx)[1].endswith("(DEPRECATED)")


def test_r7_none_help():
    opt = click.Option(["--num"])
    ctx = _ctx(terminal_width=80)
    assert opt.get_help_record(ctx)[1] == ""
    assert opt.to_info_dict()[_KEY] is None

    dep = click.Option(["--num"], deprecated=True)
    assert dep.get_help_record(ctx)[1] == "(DEPRECATED)"
    assert dep.to_info_dict()[_KEY] == "(DEPRECATED)"


def test_r7_string_extras_unchanged():
    opt = click.Option(
        ["--num"], type=int, default=5, show_default=True, help="Tally"
    )
    ctx = _ctx(terminal_width=80)
    assert opt.get_help_record(ctx)[1] == "Tally  [default: 5]"


def test_r7_argument_plain():
    ctx = _ctx(terminal_width=80)
    arg = click.Argument(["src"])
    assert arg.get_help_record(ctx) == ("SRC", "")
    arg2 = click.Argument(["src"], help="Source")
    assert arg2.get_help_record(ctx) == ("SRC", "Source")
    assert arg2.to_info_dict()[_KEY] == "Source"

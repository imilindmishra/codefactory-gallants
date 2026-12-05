from __future__ import annotations

import io
import random
import string

import pytest

import click
from click.testing import CliRunner

# The context setting key is assembled at runtime so that every use goes
# through one place.
_KEY = "_".join(["help", "on", "error"])


def _noop(**kwargs):
    return None


def _forced(value):
    # Context subclass that sets the attribute after normal construction, so
    # preserved-behaviour tests do not depend on the new constructor keyword.
    class _Ctx(click.Context):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.help_on_error = value

    return _Ctx


def _make_cmd(flag=None, extra_settings=None, **cmd_kwargs):
    settings = {"terminal_width": 80}
    if flag is not None:
        settings[_KEY] = flag
    if extra_settings:
        settings.update(extra_settings)
    return click.Command(
        "cli",
        params=[click.Option(["--count"], type=int, help="How many.")],
        callback=_noop,
        context_settings=settings,
        help="Do the thing.",
        **cmd_kwargs,
    )


def _help_for(cmd):
    ctx = click.Context(cmd, info_name="prog", terminal_width=80)
    return ctx.get_help()


def _usage_for(cmd):
    ctx = click.Context(cmd, info_name="prog", terminal_width=80)
    return ctx.get_usage()


def _make_group(group_setting=None, sub_setting=None):
    group_settings = {"terminal_width": 80}
    if group_setting is not None:
        group_settings[_KEY] = group_setting
    sub_settings = {}
    if sub_setting is not None:
        sub_settings[_KEY] = sub_setting
    sub = click.Command(
        "sub",
        params=[click.Option(["--level"], type=int, help="Level of sub.")],
        callback=_noop,
        context_settings=sub_settings,
        help="Sub help text.",
    )
    group = click.Group(
        "cli",
        commands={"sub": sub},
        context_settings=group_settings,
        help="Group help text.",
    )
    return group, sub


def _sub_help(group, sub):
    root = click.Context(group, info_name="prog", terminal_width=80)
    return click.Context(sub, parent=root, info_name=sub.name).get_help()


# ---------------------------------------------------------------- R1


def test_r1_default_is_false():
    cmd = _make_cmd()
    ctx = click.Context(cmd)
    assert ctx.help_on_error is False


def test_r1_constructor_keyword():
    cmd = _make_cmd()
    assert click.Context(cmd, help_on_error=True).help_on_error is True
    assert click.Context(cmd, help_on_error=False).help_on_error is False


def test_r1_context_settings_on_command():
    cmd = _make_cmd(flag=True)
    with cmd.make_context("prog", [], resilient_parsing=True) as ctx:
        assert ctx.help_on_error is True


def test_r1_context_settings_on_group():
    group, sub = _make_group(group_setting=True)
    with group.make_context("prog", [], resilient_parsing=True) as ctx:
        assert ctx.help_on_error is True


# ---------------------------------------------------------------- R2


def test_r2_help_blank_line_error():
    cmd = _make_cmd(flag=True)
    result = CliRunner().invoke(
        cmd, ["--count", "abc"], prog_name="prog", terminal_width=80
    )
    expected = (
        _help_for(cmd)
        + "\n\n"
        + "Error: Invalid value for '--count': 'abc' is not a valid integer.\n"
    )
    assert result.stderr == expected
    assert result.stdout == ""


def test_r2_no_usage_hint():
    cmd = _make_cmd(flag=True)
    result = CliRunner().invoke(
        cmd, ["--count", "abc"], prog_name="prog", terminal_width=80
    )
    assert "Try 'prog --help' for help." not in result.stderr
    # usage line appears only once (as the head of the help page)
    assert result.stderr.count("Usage:") == 1


def test_r2_show_writes_to_given_file():
    cmd = _make_cmd()
    ctx = click.Context(cmd, info_name="prog", terminal_width=80, help_on_error=True)
    buf = io.StringIO()
    click.UsageError("something wrong", ctx=ctx).show(file=buf)
    assert buf.getvalue() == ctx.get_help() + "\n\nError: something wrong\n"


def test_r2_property_random_inputs():
    rng = random.Random(20240607)
    for _ in range(15):
        help_text = "".join(rng.choice(string.ascii_lowercase + " ") for _ in range(30))
        help_text = help_text.strip() or "text"
        bad = "z" + "".join(
            rng.choice(string.ascii_lowercase) for _ in range(rng.randint(1, 8))
        )
        cmd = click.Command(
            "cli",
            params=[click.Option(["--count"], type=int, help=help_text)],
            callback=_noop,
            context_settings={"terminal_width": 80, _KEY: True},
        )
        result = CliRunner().invoke(
            cmd, ["--count", bad], prog_name="prog", terminal_width=80
        )
        assert result.exit_code == 2
        assert result.stdout == ""
        assert result.stderr.startswith(_help_for(cmd) + "\n\nError: ")
        assert result.stderr.endswith(
            f"Error: Invalid value for '--count': {bad!r} is not a valid integer.\n"
        )


# ---------------------------------------------------------------- R3


def test_r3_child_inherits_parent():
    parent = click.Context(_make_cmd(), help_on_error=True)
    child = click.Context(_make_cmd(), parent=parent)
    assert child.help_on_error is True


@pytest.mark.parametrize(
    ("parent_value", "child_value", "expected"),
    [
        (True, False, False),
        (False, True, True),
        (True, True, True),
        (False, False, False),
        (False, None, False),
        (True, None, True),
    ],
    ids=["t-f", "f-t", "t-t", "f-f", "f-none", "t-none"],
)
def test_r3_explicit_overrides(parent_value, child_value, expected):
    parent = click.Context(_make_cmd(), help_on_error=parent_value)
    child = click.Context(_make_cmd(), parent=parent, help_on_error=child_value)
    assert child.help_on_error is expected


def test_r3_property_random_chain():
    rng = random.Random(99)
    for _ in range(20):
        root_value = rng.choice([True, False])
        ctx = click.Context(_make_cmd(), help_on_error=root_value)
        expected = root_value
        for _ in range(rng.randint(1, 6)):
            value = rng.choice([True, False, None])
            ctx = click.Context(_make_cmd(), parent=ctx, help_on_error=value)
            if value is not None:
                expected = value
            assert ctx.help_on_error is expected


def test_r3_group_setting_reaches_subcommand_error():
    group, sub = _make_group(group_setting=True)
    result = CliRunner().invoke(
        group, ["sub", "--level", "x"], prog_name="prog", terminal_width=80
    )
    assert result.stderr.startswith(_sub_help(group, sub) + "\n\nError: ")


def test_r3_subcommand_false_overrides_group():
    group, sub = _make_group(group_setting=True, sub_setting=False)
    result = CliRunner().invoke(
        group, ["sub", "--level", "x"], prog_name="prog", terminal_width=80
    )
    assert "Try 'prog sub --help' for help." in result.stderr
    assert "Sub help text." not in result.stderr


# ---------------------------------------------------------------- R4


def test_r4_subcommand_help_shown():
    group, sub = _make_group(group_setting=True)
    result = CliRunner().invoke(
        group, ["sub", "--level", "x"], prog_name="prog", terminal_width=80
    )
    expected_help = _sub_help(group, sub)
    assert "Usage: prog sub" in expected_help
    assert result.stderr.startswith(expected_help + "\n\nError: ")
    assert "Group help text." not in result.stderr
    assert result.exit_code == 2


def test_r4_group_error_shows_group_help():
    group, sub = _make_group(group_setting=True)
    result = CliRunner().invoke(group, ["--bogus"], prog_name="prog", terminal_width=80)
    expected_help = _help_for(group)
    assert result.stderr.startswith(expected_help + "\n\nError: ")
    assert "--bogus" in result.stderr
    assert "Sub help text." not in result.stderr.split("Error:")[0].replace(
        expected_help, ""
    )


# ---------------------------------------------------------------- R5


@pytest.mark.parametrize(
    ("opt_kwargs", "args", "snippet"),
    [
        ({"type": int}, ["--val", "q"], "is not a valid integer"),
        ({"required": True}, [], "Missing option"),
        ({}, ["--nope"], "No such option"),
    ],
    ids=["bad-parameter", "missing-parameter", "no-such-option"],
)
def test_r5_subclasses_via_invocation(opt_kwargs, args, snippet):
    cmd = click.Command(
        "cli",
        params=[click.Option(["--val"], **opt_kwargs)],
        callback=_noop,
        context_settings={"terminal_width": 80, _KEY: True},
    )
    result = CliRunner().invoke(cmd, args, prog_name="prog", terminal_width=80)
    assert result.exit_code == 2
    assert _help_for(cmd) in result.output
    assert snippet in result.output


@pytest.mark.parametrize(
    "make_exc",
    [
        lambda ctx: click.UsageError("custom failure", ctx=ctx),
        lambda ctx: click.BadParameter("nope", ctx=ctx, param_hint="'--val'"),
        lambda ctx: click.MissingParameter(
            ctx=ctx, param_hint="'--val'", param_type="option"
        ),
        lambda ctx: click.NoSuchOption("--zzz", ctx=ctx),
        lambda ctx: click.BadOptionUsage("--val", "bad usage here", ctx=ctx),
    ],
    ids=["usage", "bad-parameter", "missing-parameter", "no-such-option", "bad-option"],
)
def test_r5_direct_exceptions_show(make_exc):
    cmd = _make_cmd()
    ctx = click.Context(cmd, info_name="prog", terminal_width=80, help_on_error=True)
    exc = make_exc(ctx)
    buf = io.StringIO()
    exc.show(file=buf)
    assert buf.getvalue() == (
        ctx.get_help() + "\n\n" + f"Error: {exc.format_message()}\n"
    )


def test_r5_user_raised_usage_error_with_ctx():
    @click.command(context_settings={"terminal_width": 80, _KEY: True})
    @click.pass_context
    def cli(ctx):
        raise click.UsageError("user says no", ctx=ctx)

    result = CliRunner().invoke(cli, [], prog_name="prog", terminal_width=80)
    assert result.exit_code == 2
    assert result.stderr == _help_for(cli) + "\n\nError: user says no\n"


# ---------------------------------------------------------------- R6


def test_r6_exit_code_two_when_enabled():
    cmd = _make_cmd()
    cmd.context_class = _forced(True)
    result = CliRunner().invoke(
        cmd, ["--count", "x"], prog_name="prog", terminal_width=80
    )
    assert result.exit_code == 2
    assert click.UsageError.exit_code == 2


def test_r6_exit_code_two_for_missing_with_group():
    group, sub = _make_group()
    group.context_class = _forced(True)
    result = CliRunner().invoke(group, ["nosuch"], prog_name="prog", terminal_width=80)
    assert result.exit_code == 2


# ---------------------------------------------------------------- R7


def test_r7_unchanged_when_unset():
    cmd = _make_cmd()
    result = CliRunner().invoke(
        cmd, ["--count", "x"], prog_name="prog", terminal_width=80
    )
    expected = (
        _usage_for(cmd)
        + "\nTry 'prog --help' for help.\n\n"
        + "Error: Invalid value for '--count': 'x' is not a valid integer.\n"
    )
    assert result.stderr == expected
    assert result.stdout == ""
    assert result.exit_code == 2


def test_r7_unchanged_when_explicit_false():
    cmd = _make_cmd()
    cmd.context_class = _forced(False)
    result = CliRunner().invoke(
        cmd, ["--count", "x"], prog_name="prog", terminal_width=80
    )
    expected = (
        _usage_for(cmd)
        + "\nTry 'prog --help' for help.\n\n"
        + "Error: Invalid value for '--count': 'x' is not a valid integer.\n"
    )
    assert result.stderr == expected
    assert "Do the thing." not in result.stderr


def test_r7_no_hint_without_help_option():
    cmd = _make_cmd(add_help_option=False)
    ctx = click.Context(cmd, info_name="prog", terminal_width=80)
    buf = io.StringIO()
    click.UsageError("oops", ctx=ctx).show(file=buf)
    assert buf.getvalue() == ctx.get_usage() + "\n\nError: oops\n"


# ---------------------------------------------------------------- R8


def test_r8_no_context_only_error():
    buf = io.StringIO()
    click.UsageError("plain message").show(file=buf)
    assert buf.getvalue() == "Error: plain message\n"


def test_r8_property_random_messages():
    rng = random.Random(7)
    for _ in range(20):
        msg = "".join(
            rng.choice(string.ascii_letters + string.digits + " ")
            for _ in range(rng.randint(1, 25))
        ).strip() or "m"
        buf = io.StringIO()
        click.UsageError(msg, ctx=None).show(file=buf)
        assert buf.getvalue() == f"Error: {msg}\n"

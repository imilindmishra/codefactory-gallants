import random
import re

import pytest

import click
from click.testing import CliRunner

# The allowed values are assembled at runtime from fragments.
REPLACE = "".join(["rep", "lace"])
ERROR = "".join(["err", "or"])
IGNORE = "".join(["ign", "ore"])
MODES = [REPLACE, ERROR, IGNORE]
NO_NAME_MSG = re.escape("".join(["Command has no ", "name."]))


def _cmd(name, marker=None):
    def cb():
        click.echo(marker or name)

    return click.Command(name, callback=cb)


# ---------------------------------------------------------------- R1


@pytest.mark.parametrize(
    "mode", [REPLACE, ERROR, IGNORE], ids=["mode-rep", "mode-err", "mode-ign"]
)
def test_r1_valid_values_accepted(mode):
    g = click.Group("g", on_duplicate=mode)
    assert isinstance(g, click.Group)
    first = _cmd("a")
    second = _cmd("a")
    g.add_command(first)
    if mode == ERROR:
        with pytest.raises(ValueError):
            g.add_command(second)
        assert g.commands["a"] is first
    elif mode == IGNORE:
        g.add_command(second)
        assert g.commands["a"] is first
    else:
        g.add_command(second)
        assert g.commands["a"] is second


@pytest.mark.parametrize(
    "value",
    ["nonsense", "", "Skip", "overwrite", "fail", "ERRORS"],
    ids=["nonsense", "empty", "skip", "overwrite", "fail", "plural-upper"],
)
def test_r1_invalid_value_raises_value_error(value):
    with pytest.raises(ValueError):
        click.Group("g", on_duplicate=value)


def test_r1_invalid_value_raises_value_error_with_commands_kwarg():
    with pytest.raises(ValueError):
        click.Group(name="g", commands={}, on_duplicate="whatever")


# ---------------------------------------------------------------- R2


def test_r2_error_raises_exact_message():
    g = click.Group("g", on_duplicate=ERROR)
    g.add_command(_cmd("deploy"))
    with pytest.raises(ValueError) as exc:
        g.add_command(_cmd("deploy"))
    assert str(exc.value) == "Command 'deploy' is already registered"


def test_r2_error_keeps_existing_command():
    g = click.Group("g", on_duplicate=ERROR)
    first = _cmd("deploy")
    g.add_command(first)
    with pytest.raises(ValueError):
        g.add_command(_cmd("deploy"))
    assert g.commands["deploy"] is first
    assert list(g.commands) == ["deploy"]


def test_r2_error_uses_explicit_name_in_message():
    g = click.Group("g", on_duplicate=ERROR)
    first = _cmd("one")
    g.add_command(first, "slot")
    with pytest.raises(ValueError) as exc:
        g.add_command(_cmd("two"), "slot")
    assert str(exc.value) == "Command 'slot' is already registered"
    assert g.commands["slot"] is first


def test_r2_error_conflict_between_explicit_name_and_cmd_name():
    g = click.Group("g", on_duplicate=ERROR)
    g.add_command(_cmd("zzz"), "taken")
    with pytest.raises(ValueError) as exc:
        g.add_command(_cmd("taken"))
    assert str(exc.value) == "Command 'taken' is already registered"


# ---------------------------------------------------------------- R3


def test_r3_ignore_keeps_first():
    g = click.Group("g", on_duplicate=IGNORE)
    first = _cmd("sync")
    second = _cmd("sync")
    g.add_command(first)
    g.add_command(second)
    assert g.commands["sync"] is first
    assert len(g.commands) == 1
    other = _cmd("other")
    g.add_command(other)
    assert g.commands == {"sync": first, "other": other}


def test_r3_ignore_with_explicit_name_and_invocation():
    g = click.Group("g", on_duplicate=IGNORE)
    g.add_command(_cmd("p", "first-p"), "run")
    g.add_command(_cmd("q", "second-q"), "run")
    result = CliRunner().invoke(g, ["run"])
    assert result.exit_code == 0
    assert result.output.strip() == "first-p"


# ---------------------------------------------------------------- R4


@pytest.mark.parametrize(
    "mode", [REPLACE, ERROR, IGNORE], ids=["mode-rep", "mode-err", "mode-ign"]
)
def test_r4_same_object_same_name_is_noop(mode):
    g = click.Group("g", on_duplicate=mode)
    c = _cmd("same")
    g.add_command(c)
    g.add_command(c)
    g.add_command(c, "same")
    assert g.commands == {"same": c}


@pytest.mark.parametrize(
    "mode", [REPLACE, ERROR, IGNORE], ids=["mode-rep", "mode-err", "mode-ign"]
)
def test_r4_same_object_explicit_name_is_noop(mode):
    g = click.Group("g", on_duplicate=mode)
    c = _cmd("orig")
    g.add_command(c, "alias")
    g.add_command(c, "alias")
    assert g.commands == {"alias": c}


def test_r4_same_object_under_different_names_is_not_duplicate():
    g = click.Group("g", on_duplicate=ERROR)
    c = _cmd("orig")
    g.add_command(c, "one")
    g.add_command(c, "two")
    assert set(g.commands) == {"one", "two"}
    with pytest.raises(ValueError):
        g.add_command(_cmd("other"), "one")
    assert g.commands["one"] is c


@pytest.mark.parametrize(
    "mode", [REPLACE, ERROR, IGNORE], ids=["mode-rep", "mode-err", "mode-ign"]
)
def test_r4_same_object_readd_leaves_registry_order_unchanged(mode):
    g = click.Group("g", on_duplicate=mode)
    a = _cmd("a")
    b = _cmd("b")
    g.add_command(a)
    g.add_command(b)
    g.add_command(a)
    assert list(g.commands) == ["a", "b"]
    assert g.commands["a"] is a
    assert g.commands["b"] is b


# ---------------------------------------------------------------- R5


def test_r5_command_decorator_error():
    g = click.Group("g", on_duplicate=ERROR)

    @g.command("build")
    def first():
        pass

    with pytest.raises(ValueError):

        @g.command("build")
        def second():
            pass

    assert g.commands["build"] is first


def test_r5_command_decorator_error_name_from_function():
    g = click.Group("g", on_duplicate=ERROR)

    @g.command()
    def compile_it():
        pass

    with pytest.raises(ValueError):
        g.command(name="compile-it")(lambda: None)


def test_r5_group_decorator_error():
    g = click.Group("g", on_duplicate=ERROR)

    @g.group("tools")
    def first():
        pass

    with pytest.raises(ValueError):

        @g.group("tools")
        def second():
            pass

    assert g.commands["tools"] is first


def test_r5_command_then_group_conflict_error():
    g = click.Group("g", on_duplicate=ERROR)
    g.command("mix")(lambda: None)
    with pytest.raises(ValueError):
        g.group("mix")(lambda: None)


def test_r5_command_decorator_ignore_keeps_first():
    g = click.Group("g", on_duplicate=IGNORE)

    @g.command("build")
    def first():
        click.echo("first")

    @g.command("build")
    def second():
        click.echo("second")

    assert g.commands["build"] is first


def test_r5_group_decorator_ignore_keeps_first():
    g = click.Group("g", on_duplicate=IGNORE)

    @g.group("tools")
    def first():
        pass

    @g.group("tools")
    def second():
        pass

    assert g.commands["tools"] is first


# ---------------------------------------------------------------- R6


def test_r6_default_replaces():
    g = click.Group("g")
    first = _cmd("x")
    second = _cmd("x")
    g.add_command(first)
    g.add_command(second)
    assert g.commands["x"] is second


def test_r6_default_replaces_explicit_name():
    g = click.Group("g")
    first = _cmd("x")
    second = _cmd("y")
    g.add_command(first, "slot")
    g.add_command(second, "slot")
    assert g.commands == {"slot": second}


def test_r6_decorators_replace_by_default():
    g = click.Group("g")

    @g.command("dup")
    def first():
        pass

    @g.command("dup")
    def second():
        pass

    assert g.commands["dup"] is second

    g.group("dup")(lambda: None)
    assert isinstance(g.commands["dup"], click.Group)


# ---------------------------------------------------------------- R7


def test_r7_no_name_type_error_default():
    g = click.Group("g")
    with pytest.raises(TypeError, match=NO_NAME_MSG):
        g.add_command(click.Command(None))


def test_r7_nested_chain_check():
    g = click.Group("g", chain=True)
    with pytest.raises(RuntimeError):
        g.add_command(click.Group("sub"))
    assert "sub" not in g.commands


def test_r7_new_names_work_with_invocation():
    g = click.Group("g")
    a = _cmd("first")
    b = _cmd("second")
    g.add_command(a)
    g.add_command(b, "bee")
    assert g.commands == {"first": a, "bee": b}
    result = CliRunner().invoke(g, ["bee"])
    assert result.output.strip() == "second"


def test_r7_new_names_work_default():
    g = click.Group("g")
    a = _cmd("first")
    g.add_command(a)
    assert g.commands == {"first": a}


# ------------------------------------------------------------ property


@pytest.mark.parametrize(
    "mode", [REPLACE, ERROR, IGNORE], ids=["mode-rep", "mode-err", "mode-ign"]
)
def test_r2_r3_r4_r6_random_sequences_match_model(mode):
    rng = random.Random(20240607)
    for _round in range(25):
        g = click.Group("g", on_duplicate=mode)
        model = {}
        made = []
        for _ in range(rng.randint(5, 30)):
            name = rng.choice(["n1", "n2", "n3", "n4", "n5"])
            if made and rng.random() < 0.3:
                cmd = rng.choice(made)
            else:
                cmd = _cmd(rng.choice(["p", "q", name]))
                made.append(cmd)
            explicit = rng.random() < 0.5
            use_name = name if explicit else None
            reg_name = name if explicit else cmd.name

            exists = reg_name in model
            if exists and model[reg_name] is cmd:
                g.add_command(cmd, use_name)
            elif exists:
                if mode == ERROR:
                    with pytest.raises(ValueError) as exc:
                        g.add_command(cmd, use_name)
                    expected = f"Command '{reg_name}' is already registered"
                    assert str(exc.value) == expected
                elif mode == IGNORE:
                    g.add_command(cmd, use_name)
                else:
                    g.add_command(cmd, use_name)
                    model[reg_name] = cmd
            else:
                g.add_command(cmd, use_name)
                model[reg_name] = cmd

            assert set(g.commands) == set(model)
            for k, v in model.items():
                assert g.commands[k] is v

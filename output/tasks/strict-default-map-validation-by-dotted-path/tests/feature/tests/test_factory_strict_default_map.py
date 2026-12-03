import random
import string

import click
import pytest
from click.testing import CliRunner


def _noop(**kwargs):
    pass


def _make_tree():
    """Root group 'tool' with subcommands 'build' and 'deploy'."""

    @click.group()
    @click.option("--level", default="info")
    def tool(level):
        click.echo(f"level={level}")

    @tool.command()
    @click.option("--target", default="dev")
    def build(target):
        click.echo(f"build target={target}")

    @tool.command()
    @click.option("--region", default="eu")
    def deploy(region):
        click.echo(f"deploy region={region}")

    return tool


# ---------------------------------------------------------------- R1


def test_r1_attribute_default_false():
    cmd = click.Command("c", callback=_noop)
    ctx = click.Context(cmd)
    assert ctx.strict_default_map is False


def test_r1_constructor_stores_true():
    cmd = click.Command("c", callback=_noop)
    ctx = click.Context(cmd, strict_default_map=True)
    assert ctx.strict_default_map is True


def test_r1_context_settings_accepted():
    cmd = click.Command(
        "c",
        callback=_noop,
        context_settings=dict(strict_default_map=True),
    )
    ctx = cmd.make_context("c", [])
    assert ctx.strict_default_map is True


def test_r1_make_context_kwarg():
    cmd = click.Command("c", callback=_noop)
    ctx = cmd.make_context("c", [], strict_default_map=True)
    assert ctx.strict_default_map is True


def test_r1_runner_invoke_kwarg_reaches_context():
    seen = []

    @click.command()
    @click.pass_context
    def cmd(ctx):
        seen.append(ctx.strict_default_map)

    result = CliRunner().invoke(cmd, [], strict_default_map=True)
    assert result.exit_code == 0
    assert seen == [True]


def test_r1_main_kwarg_raises_usage_error():
    cmd = click.Command("c", callback=_noop, params=[click.Option(["--size"])])
    with pytest.raises(click.UsageError):
        cmd.main(
            [],
            prog_name="c",
            standalone_mode=False,
            strict_default_map=True,
            default_map={"sizee": 3},
        )


# ---------------------------------------------------------------- R2


def test_r2_unknown_key_raises_usage_error():
    cmd = click.Command("c", callback=_noop, params=[click.Option(["--size"])])
    with pytest.raises(click.UsageError):
        cmd.make_context("c", [], strict_default_map=True, default_map={"sizes": 1})


def test_r2_exit_code_and_stderr():
    @click.command()
    @click.option("--size")
    def cmd(size):
        click.echo("ran")

    result = CliRunner().invoke(
        cmd, [], default_map={"sizes": 1}, strict_default_map=True
    )
    assert result.exit_code == 2
    assert "Usage:" in result.stderr
    assert "Unknown default_map key" in result.stderr
    assert "ran" not in result.stdout


def test_r2_known_param_key_ok():
    @click.command()
    @click.option("--size", default=1)
    def cmd(size):
        click.echo(f"size={size}")

    result = CliRunner().invoke(
        cmd, [], default_map={"size": 9}, strict_default_map=True
    )
    assert result.exit_code == 0
    assert "size=9" in result.output


def test_r2_key_is_param_name_not_option_flag():
    @click.command()
    @click.option("--hue-mode", "mode", default="a")
    def cmd(mode):
        click.echo(f"mode={mode}")

    ok = CliRunner().invoke(
        cmd, [], default_map={"mode": "b"}, strict_default_map=True
    )
    assert ok.exit_code == 0
    assert "mode=b" in ok.output

    bad = CliRunner().invoke(
        cmd, [], default_map={"hue_mode": "b"}, strict_default_map=True
    )
    assert bad.exit_code == 2


def test_r2_group_subcommand_name_is_valid_key():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["build"],
        default_map={"level": "debug", "build": {"target": "prod"}},
        strict_default_map=True,
    )
    assert result.exit_code == 0, result.stderr
    assert "build target=prod" in result.output


def test_r2_group_unknown_key_rejected_even_if_subcommand_runs():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["build"],
        default_map={"nothere": 1},
        strict_default_map=True,
    )
    assert result.exit_code == 2
    assert "nothere" in result.stderr


def test_r2_plain_command_own_name_not_valid_key():
    cmd = click.Command("c", callback=_noop, params=[click.Option(["--size"])])
    with pytest.raises(click.UsageError):
        cmd.make_context("c", [], strict_default_map=True, default_map={"c": 1})


def test_r2_argument_name_is_valid_key():
    cmd = click.Command(
        "c",
        callback=_noop,
        params=[click.Argument(["count"], required=False)],
    )
    ctx = cmd.make_context(
        "c", [], strict_default_map=True, default_map={"count": "5"}
    )
    assert ctx.params["count"] == "5"


def test_r2_non_exposed_param_name_is_valid_key():
    cmd = click.Command(
        "c",
        callback=_noop,
        params=[click.Option(["--chk"], expose_value=False, default="a")],
    )
    ctx = cmd.make_context(
        "c", [], strict_default_map=True, default_map={"chk": "b"}
    )
    assert ctx.strict_default_map is True


def test_r2_subcommand_param_name_not_valid_in_group_map():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["build"],
        default_map={"target": "x"},
        strict_default_map=True,
    )
    assert result.exit_code == 2
    assert "Unknown default_map key 'target'" in result.stderr


def test_r2_group_param_name_not_valid_in_subcommand_map():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["build"],
        default_map={"build": {"level": "x"}},
        strict_default_map=True,
    )
    assert result.exit_code == 2
    assert "Unknown default_map key 'build.level'" in result.stderr


def test_r2_subcommand_name_not_valid_in_leaf_map():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["build"],
        default_map={"build": {"deploy": {}}},
        strict_default_map=True,
    )
    assert result.exit_code == 2
    assert "Unknown default_map key 'build.deploy'" in result.stderr


# ---------------------------------------------------------------- R3


def test_r3_root_level_path():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool, ["deploy"], default_map={"lvl": "x"}, strict_default_map=True
    )
    assert result.exit_code == 2
    assert "Unknown default_map key 'lvl'" in result.stderr


def test_r3_subcommand_level_path():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["deploy"],
        default_map={"deploy": {"regio": "us"}},
        strict_default_map=True,
    )
    assert result.exit_code == 2
    assert "Unknown default_map key 'deploy.regio'" in result.stderr


def test_r3_three_level_path_excludes_root():
    leaf = click.Command("leaf", callback=_noop, params=[click.Option(["--v"])])
    mid = click.Group("mid", commands=[leaf])
    root = click.Group("root", commands=[mid])
    result = CliRunner().invoke(
        root,
        ["mid", "leaf"],
        default_map={"mid": {"leaf": {"zzz": 1}}},
        strict_default_map=True,
    )
    assert result.exit_code == 2
    assert "Unknown default_map key 'mid.leaf.zzz'" in result.stderr
    assert "root." not in result.stderr


def test_r3_usage_error_message_via_exception():
    leaf = click.Command("leaf", callback=_noop)
    root = click.Group("root", commands=[leaf])
    with pytest.raises(click.UsageError) as exc_info:
        root.main(
            ["leaf"],
            prog_name="root",
            standalone_mode=False,
            default_map={"leaf": {"oops": 1}},
            strict_default_map=True,
        )
    assert "Unknown default_map key 'leaf.oops'" in exc_info.value.message


# ---------------------------------------------------------------- R4


def test_r4_child_inherits_from_parent():
    child = click.Command("child", callback=_noop)
    parent = click.Group("parent", commands=[child])
    pctx = click.Context(parent, strict_default_map=True)
    cctx = click.Context(child, parent=pctx, info_name="child")
    assert cctx.strict_default_map is True


def test_r4_child_default_without_strict_parent():
    child = click.Command("child", callback=_noop)
    parent = click.Group("parent", commands=[child])
    pctx = click.Context(parent)
    cctx = click.Context(child, parent=pctx, info_name="child")
    assert cctx.strict_default_map is False


def test_r4_explicit_child_false_overrides():
    child = click.Command("child", callback=_noop)
    parent = click.Group("parent", commands=[child])
    pctx = click.Context(parent, strict_default_map=True)
    cctx = click.Context(
        child, parent=pctx, info_name="child", strict_default_map=False
    )
    assert cctx.strict_default_map is False


def test_r4_invocation_inherits_and_fails():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["build"],
        default_map={"build": {"targt": "x"}},
        strict_default_map=True,
    )
    assert result.exit_code == 2
    assert "build.targt" in result.stderr


def test_r4_subcommand_context_settings_can_opt_out():
    @click.command(context_settings=dict(strict_default_map=False))
    @click.option("--target")
    def lenient(target):
        click.echo("lenient ran")

    root = click.Group("root", commands=[lenient])
    pctx = click.Context(
        root,
        info_name="root",
        strict_default_map=True,
        default_map={"lenient": {"unknown": 1}},
    )
    cctx = lenient.make_context("lenient", [], parent=pctx)
    assert cctx.strict_default_map is False
    assert cctx.default_map == {"unknown": 1}


# ---------------------------------------------------------------- R5


class _LazyGroup(click.Group):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.loaded = []

    def list_commands(self, ctx):
        return ["alpha", "beta"]

    def get_command(self, ctx, cmd_name):
        if cmd_name not in ("alpha", "beta"):
            return None
        self.loaded.append(cmd_name)

        @click.command(name=cmd_name)
        @click.option("--label", default="n")
        def _cmd(label):
            click.echo(f"{cmd_name} label={label}")

        return _cmd


def test_r5_uninvoked_subcommand_inner_keys_not_checked():
    grp = _LazyGroup("lazy")
    result = CliRunner().invoke(
        grp,
        ["alpha"],
        default_map={"alpha": {"label": "z"}, "beta": {"bogus": 1}},
        strict_default_map=True,
    )
    assert result.exit_code == 0, result.stderr
    assert "alpha label=z" in result.output


def test_r5_invoked_subcommand_inner_keys_checked():
    grp = _LazyGroup("lazy")
    result = CliRunner().invoke(
        grp,
        ["beta"],
        default_map={"alpha": {"whatever": 1}, "beta": {"bogus": 1}},
        strict_default_map=True,
    )
    assert result.exit_code == 2
    assert "Unknown default_map key 'beta.bogus'" in result.stderr


def test_r5_root_context_does_not_validate_nested_eagerly():
    tool = _make_tree()
    ctx = tool.make_context(
        "tool",
        ["deploy"],
        strict_default_map=True,
        default_map={"build": {"badkey": 1}, "deploy": {"region": "us"}},
    )
    assert ctx.default_map["build"] == {"badkey": 1}


def test_r5_sub_key_valid_without_invoking_it():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["deploy"],
        default_map={"build": {"junk": 1}},
        strict_default_map=True,
    )
    assert result.exit_code == 0, result.stderr
    assert "deploy region=eu" in result.output


# ---------------------------------------------------------------- R6


def test_r6_default_ignores_unknown_root_and_nested():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["build"],
        default_map={"junk": 1, "build": {"junk2": 2}},
    )
    assert result.exit_code == 0, result.stderr
    assert "build target=dev" in result.output


def test_r1_explicit_false_ignores_unknown():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["deploy"],
        default_map={"junk": 1, "deploy": {"junk2": 2}},
        strict_default_map=False,
    )
    assert result.exit_code == 0, result.stderr


def test_r6_plain_command_ignores_unknown():
    cmd = click.Command("c", callback=_noop, params=[click.Option(["--size"])])
    ctx = cmd.make_context("c", [], default_map={"nope": 1})
    assert ctx.default_map == {"nope": 1}


# ---------------------------------------------------------------- R7


def test_r7_defaults_applied():
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["build"],
        default_map={"level": "trace", "build": {"target": "stage"}},
    )
    assert result.exit_code == 0, result.stderr
    assert "level=trace" in result.output
    assert "build target=stage" in result.output


def test_r2_defaults_applied_in_strict_mode():
    strict = True
    tool = _make_tree()
    result = CliRunner().invoke(
        tool,
        ["build"],
        default_map={"level": "trace", "build": {"target": "stage"}},
        strict_default_map=strict,
    )
    assert result.exit_code == 0, result.stderr
    assert "level=trace" in result.output
    assert "build target=stage" in result.output


def test_r7_subcommand_map_looked_up_by_info_name():
    tool = _make_tree()
    ctxs = []

    @tool.command()
    @click.pass_context
    def probe(ctx):
        ctxs.append(ctx)

    result = CliRunner().invoke(
        tool,
        ["probe"],
        default_map={"probe": {}},
    )
    assert result.exit_code == 0, result.stderr
    assert ctxs[0].default_map == {}


def test_r2_subcommand_map_looked_up_by_info_name_in_strict_mode():
    strict = True
    tool = _make_tree()
    ctxs = []

    @tool.command()
    @click.pass_context
    def probe(ctx):
        ctxs.append(ctx)

    result = CliRunner().invoke(
        tool,
        ["probe"],
        default_map={"probe": {}},
        strict_default_map=strict,
    )
    assert result.exit_code == 0, result.stderr
    assert ctxs[0].default_map == {}


# ---------------------------------------------------------------- property


def _rand_name(rng, taken):
    while True:
        length = rng.randint(3, 7)
        name = "".join(rng.choice(string.ascii_lowercase) for _ in range(length))
        if name not in taken and name != "help" and name != "val":
            taken.add(name)
            return name


def _build_chain(rng):
    """Build root group -> nested groups -> leaf command with random names."""
    taken = set()
    depth = rng.randint(1, 3)
    names = [_rand_name(rng, taken) for _ in range(depth)]
    node = click.Command(names[-1], callback=_noop, params=[click.Option(["--val"])])
    for nm in reversed(names[:-1]):
        node = click.Group(nm, commands=[node], params=[click.Option(["--val"])])
    root = click.Group("rootcmd", commands=[node], params=[click.Option(["--val"])])
    return root, names, taken


def test_r3_property_random_dotted_paths():
    rng = random.Random(20240607)
    for _ in range(40):
        root, names, taken = _build_chain(rng)
        # level 0 = root map, level k = map of names[k-1]
        level = rng.randint(0, len(names))
        bad = _rand_name(rng, taken)

        current = {bad: 1, "val": "x"}
        for nm in reversed(names[:level]):
            current = {nm: current}
        default_map = current

        expected = ".".join([*names[:level], bad])

        strict = CliRunner().invoke(
            root, names, default_map=default_map, strict_default_map=True
        )
        assert strict.exit_code == 2, (names, level, strict.output)
        assert f"Unknown default_map key '{expected}'" in strict.stderr

        lax = CliRunner().invoke(root, names, default_map=default_map)
        assert lax.exit_code == 0, (names, level, lax.stderr)


def test_r7_property_valid_maps_pass_when_lax():
    rng = random.Random(987654)
    for _ in range(40):
        root, names, _taken = _build_chain(rng)

        current = {"val": str(rng.randint(0, 99))}
        for nm in reversed(names):
            current = {nm: current, "val": str(rng.randint(0, 99))}

        lax = CliRunner().invoke(root, names, default_map=current)
        assert lax.exit_code == 0, (names, lax.stderr)


def test_r2_property_valid_maps_pass_in_strict_mode():
    rng = random.Random(987654)
    for _ in range(40):
        root, names, _taken = _build_chain(rng)

        current = {"val": str(rng.randint(0, 99))}
        for nm in reversed(names):
            current = {nm: current, "val": str(rng.randint(0, 99))}

        strict = CliRunner().invoke(
            root, names, default_map=current, strict_default_map=True
        )
        assert strict.exit_code == 0, (names, strict.stderr)

        lax = CliRunner().invoke(root, names, default_map=current)
        assert lax.exit_code == 0, (names, lax.stderr)

import random

import click
from click.testing import CliRunner


def _noop_cmd(name):
    return click.Command(name, callback=lambda: None, help=f"Help for {name}.")


def _make_group(names, **kwargs):
    group = click.Group("cli", **kwargs)
    for n in names:
        group.add_command(_noop_cmd(n))
    return group


def _ctx(command):
    return click.Context(command, info_name="cli")


def _help_order(group, names):
    result = CliRunner().invoke(group, ["--help"], terminal_width=80)
    assert result.exit_code == 0
    out = result.stdout
    section = out.split("Commands:", 1)[1]
    positions = {n: section.find(f"  {n} ") for n in names}
    present = [n for n in names if positions[n] >= 0]
    return sorted(present, key=lambda n: positions[n]), section


# ---------------------------------------------------------------- R1


def test_r1_init_stores_attribute():
    assert click.Group("g", sort_commands=False).sort_commands is False
    assert click.Group("g", sort_commands=True).sort_commands is True


def test_r1_decorator_forwards_keyword():
    @click.group(sort_commands=False)
    def cli():
        pass

    assert cli.sort_commands is False

    @click.group()
    def cli2():
        pass

    assert cli2.sort_commands is True


def test_r1_group_method_forwards_keyword():
    parent = click.Group("parent")

    @parent.group(sort_commands=False)
    def child():
        pass

    @parent.group()
    def child2():
        pass

    assert child.sort_commands is False
    assert child2.sort_commands is True


# ---------------------------------------------------------------- R2


def test_r2_constructor_commands_keep_order():
    cmds = {n: _noop_cmd(n) for n in ["mango", "kiwi", "banana", "lime"]}
    group = click.Group("cli", commands=cmds, sort_commands=False)
    assert group.list_commands(_ctx(group)) == ["mango", "kiwi", "banana", "lime"]


def test_r2_add_command_keeps_order():
    group = _make_group(["yak", "emu", "newt"], sort_commands=False)
    assert group.list_commands(_ctx(group)) == ["yak", "emu", "newt"]


def test_r2_decorators_keep_call_order():
    group = click.Group("cli", sort_commands=False)

    @group.command()
    def zulu():
        pass

    @group.group()
    def alpha():
        pass

    @group.command(name="mid")
    def whatever():
        pass

    group.add_command(_noop_cmd("beta"))
    assert group.list_commands(_ctx(group)) == ["zulu", "alpha", "mid", "beta"]


def test_r2_mixed_registration_styles():
    group = click.Group(
        "cli", commands={"q": _noop_cmd("q"), "c": _noop_cmd("c")}, sort_commands=False
    )
    group.add_command(_noop_cmd("a"))

    @group.command()
    def b():
        pass

    assert group.list_commands(_ctx(group)) == ["q", "c", "a", "b"]


# ---------------------------------------------------------------- R3


def test_r3_help_registration_order():
    names = ["tulip", "daisy", "rose", "lily"]
    group = _make_group(names, sort_commands=False)
    order, _ = _help_order(group, names)
    assert order == names


def test_r3_help_hidden_omitted():
    group = click.Group("cli", sort_commands=False)
    group.add_command(_noop_cmd("tulip"))
    group.add_command(click.Command("secret", callback=lambda: None, hidden=True))
    group.add_command(_noop_cmd("daisy"))
    group.add_command(_noop_cmd("aster"))
    order, section = _help_order(group, ["tulip", "daisy", "aster", "secret"])
    assert order == ["tulip", "daisy", "aster"]
    assert "secret" not in section


# ---------------------------------------------------------------- R4


def test_r4_completion_registration_order():
    group = _make_group(["zed", "alpha", "mu"], sort_commands=False)
    items = group.shell_complete(_ctx(group), "")
    assert [i.value for i in items] == ["zed", "alpha", "mu"]


def test_r4_completion_prefix_filter_keeps_order():
    group = _make_group(["sun", "moon", "star", "salt", "sky"], sort_commands=False)
    items = group.shell_complete(_ctx(group), "s")
    assert [i.value for i in items] == ["sun", "star", "salt", "sky"]


# ---------------------------------------------------------------- R5


def _collection(own, sources, **kwargs):
    coll = click.CommandCollection(
        "coll", sources=[_make_group(s, sort_commands=False) for s in sources], **kwargs
    )
    for n in own:
        coll.add_command(_noop_cmd(n))
    return coll


def test_r5_accepts_option_and_attribute():
    coll = click.CommandCollection("c", sort_commands=False)
    assert coll.sort_commands is False


def test_r5_union_first_seen_order():
    coll = _collection([], [["y", "x"], ["z", "x"]], sort_commands=False)
    assert coll.list_commands(_ctx(coll)) == ["y", "x", "z"]


def test_r6_own_commands_first_in_collection_order():
    coll = _collection(
        ["own2", "own1"], [["s2", "own1", "s1"], ["s0"]], sort_commands=False
    )
    assert coll.list_commands(_ctx(coll)) == ["own2", "own1", "s2", "s1", "s0"]


def test_r5_duplicate_listed_once_at_first_position():
    coll = _collection(
        [], [["k", "j"], ["j", "i", "k"], ["h", "i"]], sort_commands=False
    )
    assert coll.list_commands(_ctx(coll)) == ["k", "j", "i", "h"]


# ---------------------------------------------------------------- R6


def test_r6_collection_default_sorts_unsorted_sources():
    src = _make_group(["plum", "grape"], sort_commands=False)
    coll = click.CommandCollection("c", sources=[src])
    assert coll.list_commands(_ctx(coll)) == ["grape", "plum"]


def test_r5_collection_unsorted_uses_source_list_commands_order():
    src1 = _make_group(["plum", "grape"], sort_commands=True)
    src2 = _make_group(["fig", "grape", "date"], sort_commands=True)
    coll = click.CommandCollection("c", sources=[src1, src2], sort_commands=False)
    # sources' own list_commands are sorted, collection keeps first-seen order
    assert coll.list_commands(_ctx(coll)) == ["grape", "plum", "date", "fig"]


def test_r6_collection_unsorted_with_unsorted_source_and_own():
    src = _make_group(["plum", "grape"], sort_commands=False)
    coll = click.CommandCollection("c", sources=[src], sort_commands=False)
    coll.add_command(_noop_cmd("zz"))
    assert coll.list_commands(_ctx(coll)) == ["zz", "plum", "grape"]


# ---------------------------------------------------------------- R7


def test_r7_default_list_commands_sorted():
    group = _make_group(["plum", "grape", "fig"])
    assert group.list_commands(_ctx(group)) == ["fig", "grape", "plum"]


def test_r1_explicit_true_sorted():
    group = _make_group(["plum", "grape", "fig"], sort_commands=True)
    assert group.list_commands(_ctx(group)) == sorted(group.commands)


def test_r7_help_alphabetical():
    names = ["tulip", "daisy", "rose", "lily"]
    group = _make_group(names)
    order, _ = _help_order(group, names)
    assert order == sorted(names)


def test_r7_completion_alphabetical():
    group = _make_group(["sun", "moon", "star", "salt"])
    items = group.shell_complete(_ctx(group), "s")
    assert [i.value for i in items] == ["salt", "star", "sun"]


# ---------------------------------------------------------------- R8


def test_r8_collection_default_sorted_union():
    s1 = _make_group(["z", "bee", "a"])
    s2 = _make_group(["m", "a"])
    coll = click.CommandCollection("coll", sources=[s1, s2])
    coll.add_command(_noop_cmd("own"))
    coll.add_command(_noop_cmd("bee"))
    assert coll.list_commands(_ctx(coll)) == ["a", "bee", "m", "own", "z"]


def test_r8_collection_default_with_sorted_sources():
    s1 = _make_group(["d", "c"])
    s2 = _make_group(["c", "b"])
    coll = click.CommandCollection("c", sources=[s1, s2])
    assert coll.list_commands(_ctx(coll)) == ["b", "c", "d"]


# ---------------------------------------------------------------- property


def test_r2_property_random_group_orders():
    rng = random.Random(20240607)
    pool = [f"cmd{i}" for i in range(30)]

    for _ in range(25):
        names = rng.sample(pool, rng.randint(1, 15))
        unsorted_group = _make_group(names, sort_commands=False)
        sorted_group = _make_group(names)
        assert unsorted_group.list_commands(_ctx(unsorted_group)) == names
        assert sorted_group.list_commands(_ctx(sorted_group)) == sorted(names)


def test_r6_property_random_collection_union():
    rng = random.Random(987654)
    pool = [f"name{i}" for i in range(30)]

    for _ in range(25):
        own = rng.sample(pool, rng.randint(0, 4))
        srcs = [rng.sample(pool, rng.randint(0, 8)) for _ in range(rng.randint(1, 4))]
        expected = list(dict.fromkeys(own + [n for s in srcs for n in s]))

        coll = _collection(own, srcs, sort_commands=False)
        assert coll.list_commands(_ctx(coll)) == expected

        coll_sorted = _collection(own, srcs)
        assert coll_sorted.list_commands(_ctx(coll_sorted)) == sorted(expected)

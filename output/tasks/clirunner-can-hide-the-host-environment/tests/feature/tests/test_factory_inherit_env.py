import json
import os
import random

import pytest

import click
from click.testing import CliRunner


@click.command()
def dump():
    click.echo(json.dumps(dict(os.environ), sort_keys=True))


def _seen(result):
    assert result.exception is None, result.exception
    return json.loads(result.output)


# ---------------------------------------------------------------- R1


def test_r1_host_variable_hidden_during_invoke(monkeypatch):
    monkeypatch.setenv("CLICKFX_HOSTVAR", "host-value")

    @click.command()
    def cmd():
        click.echo(os.environ.get("CLICKFX_HOSTVAR", "<missing>"))

    result = CliRunner(inherit_env=False).invoke(cmd)
    assert result.output.strip() == "<missing>"


def test_r1_environment_contains_only_supplied_entries(monkeypatch):
    monkeypatch.setenv("CLICKFX_HOST_A", "a")
    monkeypatch.setenv("CLICKFX_HOST_B", "b")
    runner = CliRunner(inherit_env=False, env={"CLICKFX_R": "r"})
    seen = _seen(runner.invoke(dump, env={"CLICKFX_C": "c"}))
    assert seen == {"CLICKFX_R": "r", "CLICKFX_C": "c"}


def test_r1_empty_environment_when_nothing_supplied(monkeypatch):
    monkeypatch.setenv("CLICKFX_HOST_A", "a")
    seen = _seen(CliRunner(inherit_env=False).invoke(dump))
    assert seen == {}


def test_r1_isolation_hides_host_variables(monkeypatch):
    monkeypatch.setenv("CLICKFX_HOST_ISO", "yes")
    runner = CliRunner(inherit_env=False, env={"CLICKFX_ONLY": "1"})
    with runner.isolation(env={"CLICKFX_TWO": "2"}):
        assert dict(os.environ) == {"CLICKFX_ONLY": "1", "CLICKFX_TWO": "2"}


def test_r1_random_property(monkeypatch):
    rng = random.Random(1234)
    for round_no in range(15):
        host_keys = [f"CLICKFX_H{round_no}_{i}" for i in range(rng.randint(1, 5))]
        for k in host_keys:
            monkeypatch.setenv(k, str(rng.randint(0, 99)))
        runner_env = {
            f"CLICKFX_RE{rng.randint(0, 4)}": str(rng.randint(0, 9))
            for _ in range(rng.randint(0, 4))
        }
        call_env = {
            f"CLICKFX_RE{rng.randint(0, 4)}": str(rng.randint(0, 9))
            for _ in range(rng.randint(0, 4))
        }
        expected = dict(runner_env)
        expected.update(call_env)
        before = dict(os.environ)
        runner = CliRunner(inherit_env=False, env=runner_env)
        seen = _seen(runner.invoke(dump, env=call_env))
        assert seen == expected
        assert dict(os.environ) == before


# ---------------------------------------------------------------- R2


def test_r2_call_env_overrides_runner_env():
    @click.command()
    def cmd():
        click.echo(os.environ["CLICKFX_LVL"])

    runner = CliRunner(inherit_env=False, env={"CLICKFX_LVL": "low"})
    assert runner.invoke(cmd, env={"CLICKFX_LVL": "high"}).output.strip() == "high"


def test_r2_runner_value_used_when_call_does_not_override():
    runner = CliRunner(
        inherit_env=False, env={"CLICKFX_P": "p-runner", "CLICKFX_Q": "q-runner"}
    )
    seen = _seen(runner.invoke(dump, env={"CLICKFX_Q": "q-call"}))
    assert seen == {"CLICKFX_P": "p-runner", "CLICKFX_Q": "q-call"}


def test_r2_override_in_isolation():
    runner = CliRunner(inherit_env=False, env={"CLICKFX_K": "runner"})
    with runner.isolation(env={"CLICKFX_K": "call"}):
        assert os.environ["CLICKFX_K"] == "call"


# ---------------------------------------------------------------- R3


@pytest.mark.parametrize(
    ("runner_env", "call_env"),
    [
        ({"CLICKFX_HOSTN": None}, None),
        (None, {"CLICKFX_HOSTN": None}),
        ({"CLICKFX_HOSTN": None}, {"CLICKFX_HOSTN": None}),
    ],
    ids=["runner-unset", "call-unset", "both-unset"],
)
def test_r3_null_values_are_omitted(monkeypatch, runner_env, call_env):
    monkeypatch.setenv("CLICKFX_HOSTN", "present")
    runner = CliRunner(inherit_env=False, env=runner_env)
    seen = _seen(runner.invoke(dump, env=call_env))
    assert "CLICKFX_HOSTN" not in seen
    assert seen == {}


def test_r3_call_null_removes_runner_value():
    runner = CliRunner(
        inherit_env=False, env={"CLICKFX_B": "7", "CLICKFX_KEEP": "k"}
    )
    seen = _seen(runner.invoke(dump, env={"CLICKFX_B": None}))
    assert seen == {"CLICKFX_KEEP": "k"}


def test_r3_call_value_overrides_runner_null():
    runner = CliRunner(inherit_env=False, env={"CLICKFX_Z": None})
    seen = _seen(runner.invoke(dump, env={"CLICKFX_Z": "back"}))
    assert seen == {"CLICKFX_Z": "back"}


def test_r3_null_in_isolation():
    runner = CliRunner(inherit_env=False, env={"CLICKFX_Q": "1"})
    with runner.isolation(env={"CLICKFX_Q": None}):
        assert "CLICKFX_Q" not in os.environ


# ---------------------------------------------------------------- R4


def test_r4_environment_restored_after_invoke(monkeypatch):
    monkeypatch.setenv("CLICKFX_H1", "one")
    monkeypatch.setenv("CLICKFX_H2", "two")
    before = dict(os.environ)

    @click.command()
    def cmd():
        os.environ["CLICKFX_ADDED"] = "new"
        os.environ["CLICKFX_H1"] = "changed"

    runner = CliRunner(inherit_env=False, env={"CLICKFX_H2": "other"})
    result = runner.invoke(cmd, env={"CLICKFX_CALL": "c"})
    assert result.exit_code == 0
    assert dict(os.environ) == before
    assert "CLICKFX_ADDED" not in os.environ
    assert os.environ["CLICKFX_H2"] == "two"


def test_r4_restored_after_exception_caught(monkeypatch):
    monkeypatch.setenv("CLICKFX_H1", "one")
    before = dict(os.environ)

    @click.command()
    def cmd():
        os.environ["CLICKFX_ADDED"] = "new"
        raise RuntimeError("boom")

    result = CliRunner(inherit_env=False, env={"CLICKFX_R": "1"}).invoke(cmd)
    assert isinstance(result.exception, RuntimeError)
    assert dict(os.environ) == before


def test_r4_restored_when_exception_propagates(monkeypatch):
    monkeypatch.setenv("CLICKFX_H1", "one")
    before = dict(os.environ)

    @click.command()
    def cmd():
        os.environ["CLICKFX_ADDED"] = "new"
        raise ValueError("propagate")

    runner = CliRunner(inherit_env=False, env={"CLICKFX_R": "1"})
    with pytest.raises(ValueError, match="propagate"):
        runner.invoke(cmd, catch_exceptions=False)
    assert dict(os.environ) == before


def test_r4_restored_after_isolation(monkeypatch):
    monkeypatch.setenv("CLICKFX_H1", "one")
    before = dict(os.environ)
    runner = CliRunner(inherit_env=False)
    with runner.isolation(env={"CLICKFX_X": "x"}):
        os.environ["CLICKFX_Y"] = "y"
        assert "CLICKFX_H1" not in os.environ
    assert dict(os.environ) == before


def test_r4_restored_after_isolation_error(monkeypatch):
    monkeypatch.setenv("CLICKFX_H1", "one")
    before = dict(os.environ)
    runner = CliRunner(inherit_env=False)
    with pytest.raises(KeyError):
        with runner.isolation(env={"CLICKFX_X": "x"}):
            raise KeyError("k")
    assert dict(os.environ) == before


# ---------------------------------------------------------------- R5


def test_r5_default_inherits_host(monkeypatch):
    monkeypatch.setenv("CLICKFX_HOSTD", "hostval")

    @click.command()
    def cmd():
        click.echo(os.environ.get("CLICKFX_HOSTD", "<absent>"))

    assert CliRunner().invoke(cmd).output.strip() == "hostval"


def test_r5_env_applied_on_top_and_restored(monkeypatch):
    monkeypatch.setenv("CLICKFX_HOSTD", "hostval")
    monkeypatch.setenv("CLICKFX_GONE", "here")
    before = dict(os.environ)
    runner = CliRunner(env={"CLICKFX_HOSTD": "runner"})
    seen = _seen(runner.invoke(dump, env={"CLICKFX_NEW": "n", "CLICKFX_GONE": None}))
    assert seen["CLICKFX_HOSTD"] == "runner"
    assert seen["CLICKFX_NEW"] == "n"
    assert "CLICKFX_GONE" not in seen
    assert dict(os.environ) == before


def test_r5_isolation_default(monkeypatch):
    monkeypatch.setenv("CLICKFX_HOSTD", "hostval")
    before = dict(os.environ)
    with CliRunner().isolation(env={"CLICKFX_HOSTD": None, "CLICKFX_N": "1"}):
        assert "CLICKFX_HOSTD" not in os.environ
        assert os.environ["CLICKFX_N"] == "1"
    assert dict(os.environ) == before


def test_r5_random_property(monkeypatch):
    rng = random.Random(99)
    for round_no in range(15):
        for i in range(rng.randint(1, 4)):
            monkeypatch.setenv(f"CLICKFX_P{round_no}_{i}", str(rng.randint(0, 9)))
        names = [f"CLICKFX_P{round_no}_{i}" for i in range(5)]
        env = {}
        for n in names:
            roll = rng.random()
            if roll < 0.3:
                env[n] = None
            elif roll < 0.6:
                env[n] = str(rng.randint(100, 200))
        before = dict(os.environ)
        expected = dict(before)
        for k, v in env.items():
            if v is None:
                expected.pop(k, None)
            else:
                expected[k] = v
        seen = _seen(CliRunner().invoke(dump, env=env))
        assert seen == expected
        assert dict(os.environ) == before


# ---------------------------------------------------------------- R6


def test_r6_make_env_merges_with_precedence():
    runner = CliRunner(env={"M": "red", "N": "green"})
    assert dict(runner.make_env({"N": "blue", "O": "pink"})) == {
        "M": "red",
        "N": "blue",
        "O": "pink",
    }


def test_r6_make_env_without_overrides_and_with_null():
    runner = CliRunner(env={"M": "red"})
    assert dict(runner.make_env()) == {"M": "red"}
    assert dict(runner.make_env({"M": None})) == {"M": None}
    assert dict(CliRunner().make_env({"Z": "9"})) == {"Z": "9"}

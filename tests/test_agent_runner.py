import json
import tomllib
from pathlib import Path

import pytest

from factory.agents import runner as ar

REPO = Path(__file__).resolve().parent.parent
SECRET = "sk-test-value-never-written-anywhere"
MSGS = [{"role": "user", "content": "propose a feature"}]


def config(**role_overrides):
    cfg = {
        "providers": {
            "primary": {"base_url": "https://primary.invalid/v1/", "api_key_env": "KEY_A"},
            "secondary": {"base_url": "https://secondary.invalid/v1", "api_key_env": "KEY_B"},
        },
        "roles": {
            "propose": {
                "provider": "primary",
                "model": "model-a",
                "temperature": 0.7,
                "max_tokens": 100,
            },
            "solver_c": {
                "provider": "secondary",
                "model": "model-b",
                "fallback_provider": "primary",
                "fallback_model": "model-a2",
                "temperature": 0.0,
                "max_tokens": 100,
            },
        },
        "prices": {
            "model-a": {"input_usd_per_mtok": 2.0, "output_usd_per_mtok": 10.0},
            "model-b": {"input_usd_per_mtok": 3.0, "output_usd_per_mtok": 15.0},
            "model-a2": {"input_usd_per_mtok": 1.0, "output_usd_per_mtok": 4.0},
        },
        "budget": {"usd": 1.0},
    }
    cfg["roles"]["propose"].update(role_overrides)
    return cfg


class FakeTransport:
    """Stands in for the HTTP endpoint and records every request it receives."""

    def __init__(self, text="card text", usage=None):
        self.calls, self.text = [], text
        self.usage = usage or {"prompt_tokens": 1000, "completion_tokens": 500}

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, body))
        return {"choices": [{"message": {"content": self.text}}], "usage": self.usage}


def make(tmp_path, transport=None, env=None, cfg=None, replay=False):
    env = {"KEY_A": SECRET} if env is None else env
    return ar.AgentRunner(
        tmp_path, cfg or config(), transport=transport or FakeTransport(), replay=replay, env=env
    )


def test_live_call_hits_the_configured_endpoint_and_caches(tmp_path):
    t = FakeTransport()
    result = make(tmp_path, t).run("propose", MSGS)
    url, headers, body = t.calls[0]
    assert url == "https://primary.invalid/v1/chat/completions"
    assert headers["Authorization"] == f"Bearer {SECRET}"
    assert body == {"model": "model-a", "messages": MSGS, "temperature": 0.7, "max_tokens": 100}
    assert result.text == "card text" and not result.cached
    assert result.cost_usd == pytest.approx((1000 * 2.0 + 500 * 10.0) / 1e6)
    assert (tmp_path / "cache" / "llm" / f"{result.cache_key}.json").exists()


def test_identical_call_is_served_from_cache_and_not_logged(tmp_path):
    t = FakeTransport()
    first = make(tmp_path, t).run("propose", MSGS)
    log_before = (tmp_path / "reports" / "cost.jsonl").read_text()
    second = make(tmp_path, t).run("propose", MSGS)
    assert len(t.calls) == 1 and second.cached and second.text == first.text
    assert second.cost_usd == 0.0
    assert (tmp_path / "reports" / "cost.jsonl").read_text() == log_before


@pytest.mark.parametrize(
    "change",
    [{"temperature": 0.1}, {"max_tokens": 99}, {"model": "model-b"}],
    ids=["temperature", "max-tokens", "model"],
)
def test_cache_key_covers_model_and_parameters(tmp_path, change):
    base = make(tmp_path).run("propose", MSGS).cache_key
    other = make(tmp_path, cfg=config(**change)).run("propose", MSGS).cache_key
    assert base != other
    route = make(tmp_path).route("propose")
    assert ar.cache_key(route, MSGS, {}) != ar.cache_key(
        route, [{"role": "user", "content": "x"}], {}
    )


def test_cost_log_records_each_paid_call_without_secrets(tmp_path):
    runner = make(tmp_path)
    runner.run("propose", MSGS)
    runner.run("propose", [{"role": "user", "content": "another"}])
    lines = [json.loads(x) for x in (tmp_path / "reports" / "cost.jsonl").read_text().splitlines()]
    assert len(lines) == 2 and all(line["model"] == "model-a" for line in lines)
    assert runner.spent_usd() == pytest.approx(2 * 0.007)
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text()


def test_budget_cap_stops_paid_calls_and_records_it(tmp_path):
    (tmp_path / "BLOCKED.md").write_text("# BLOCKED\n\n(none)\n")
    t = FakeTransport(usage={"prompt_tokens": 100_000, "completion_tokens": 100_000})
    runner = make(tmp_path, t)
    runner.run("propose", MSGS)  # costs 1.2 USD, over the 1.0 budget
    with pytest.raises(ar.BudgetExceeded):
        runner.run("propose", [{"role": "user", "content": "one more"}])
    assert len(t.calls) == 1
    assert "Budget reached" in (tmp_path / "BLOCKED.md").read_text()
    # A cached answer is still served once the budget is gone.
    assert runner.run("propose", MSGS).cached


def test_budget_environment_variable_overrides_config(tmp_path):
    runner = make(tmp_path, env={"KEY_A": SECRET, "FACTORY_BUDGET_USD": "0"})
    with pytest.raises(ar.BudgetExceeded):
        runner.run("propose", MSGS)


def test_replay_mode_never_calls_the_network(tmp_path):
    make(tmp_path).run("propose", MSGS)  # fills the cache
    t = FakeTransport()
    replay = make(tmp_path, t, env={}, replay=True)
    assert replay.run("propose", MSGS).cached
    with pytest.raises(ar.CacheMiss):
        replay.run("propose", [{"role": "user", "content": "not cached"}])
    assert t.calls == []


def test_replay_mode_from_environment(tmp_path):
    runner = ar.AgentRunner(
        tmp_path, config(), transport=FakeTransport(), env={"FACTORY_REPLAY": "1", "KEY_A": SECRET}
    )
    with pytest.raises(ar.CacheMiss):
        runner.run("propose", MSGS)


@pytest.mark.parametrize(
    ("cfg", "env", "message"),
    [
        (config(model=""), {"KEY_A": SECRET}, "set [roles.propose].model"),
        (config(), {}, "KEY_A is not set"),
        (config(model="unpriced"), {"KEY_A": SECRET}, 'no [prices."unpriced"]'),
    ],
    ids=["empty-model", "missing-key", "missing-price"],
)
def test_live_call_refuses_incomplete_setup(tmp_path, cfg, env, message):
    t = FakeTransport()
    with pytest.raises(ar.AgentError, match=message.replace("[", r"\[").replace(".", r"\.")):
        make(tmp_path, t, env=env, cfg=cfg).run("propose", MSGS)
    assert t.calls == []


def test_agent_c_uses_another_vendor_when_its_key_is_set_and_labels_it(tmp_path):
    with_b = make(tmp_path, env={"KEY_A": SECRET, "KEY_B": "kb"}).route("solver_c")
    assert (with_b.provider, with_b.model, with_b.label) == (
        "secondary",
        "model-b",
        "different vendor",
    )
    without_b = make(tmp_path).route("solver_c")
    assert (without_b.provider, without_b.model, without_b.label) == (
        "primary",
        "model-a2",
        "same vendor, different model",
    )


def test_fake_runner_returns_recorded_outputs_and_nothing_else(tmp_path):
    cfg = config()
    fixtures = tmp_path / "fixtures"
    ar.record_fixture(fixtures, cfg, "propose", MSGS, "recorded card")
    fake = ar.FakeAgentRunner(tmp_path, cfg, fixtures)
    result = fake.run("propose", MSGS)
    assert result.text == "recorded card" and result.cached
    with pytest.raises(ar.CacheMiss):
        fake.run("propose", [{"role": "user", "content": "unrecorded"}])
    assert not (tmp_path / "reports" / "cost.jsonl").exists()


def test_real_config_has_every_role_and_no_hard_coded_model():
    cfg = tomllib.loads((REPO / "factory.toml").read_text())
    assert set(cfg["roles"]) >= {"propose", "spec", "solver_a", "testgen_b", "repair", "solver_c"}
    for role in cfg["roles"].values():
        assert role["provider"] in cfg["providers"]
    source = (REPO / "factory" / "agents" / "runner.py").read_text()
    assert "gpt" not in source.lower() and "claude" not in source.lower()


# -- 3.10: budget and cache correctness ------------------------------------------------------
def test_single_call_that_could_blow_the_budget_is_refused(tmp_path):
    """M3 review: one call cost 100 USD under a 1 USD budget. The bound uses max_tokens."""
    cfg = config(max_tokens=10_000_000)  # 10M output tokens at 10 USD/Mtok = 100 USD
    t = FakeTransport()
    with pytest.raises(ar.BudgetExceeded, match="this call up to 100"):
        make(tmp_path, t, cfg=cfg).run("propose", MSGS)
    assert t.calls == []


def test_estimate_is_an_upper_bound_for_the_call(tmp_path):
    runner = make(tmp_path)
    params = runner.params("propose")
    estimate = runner.estimate_usd("model-a", MSGS, params)
    worst = runner.price(
        "model-a",
        {"prompt_tokens": len(json.dumps(MSGS)) // 4, "completion_tokens": params["max_tokens"]},
    )
    assert estimate >= worst > 0


def test_billed_call_with_a_malformed_reply_is_still_logged(tmp_path):
    def malformed(url, headers, body):
        return {"usage": {"prompt_tokens": 1000, "completion_tokens": 1000}, "oops": True}

    runner = make(tmp_path, transport=malformed)
    with pytest.raises(ar.AgentError, match="unexpected response shape"):
        runner.run("propose", MSGS)
    assert runner.spent_usd() == pytest.approx((1000 * 2.0 + 1000 * 10.0) / 1e6)


def test_same_model_name_at_another_provider_is_a_cache_miss(tmp_path):
    cfg = config()
    cfg["roles"]["other"] = {**cfg["roles"]["propose"], "provider": "secondary"}
    t = FakeTransport()
    runner = make(tmp_path, t, env={"KEY_A": SECRET, "KEY_B": "kb"}, cfg=cfg)
    runner.run("propose", MSGS)
    second = runner.run("other", MSGS)
    assert not second.cached and second.provider == "secondary" and len(t.calls) == 2


@pytest.mark.parametrize(
    "budget", ["inf", "nan", "-1", "lots"], ids=["inf", "nan", "negative", "text"]
)
def test_budget_must_be_finite_and_non_negative(tmp_path, budget):
    runner = make(tmp_path, env={"KEY_A": SECRET, "FACTORY_BUDGET_USD": budget})
    with pytest.raises(ar.AgentError, match="budget"):
        runner.run("propose", MSGS)


def test_role_without_max_tokens_is_refused(tmp_path):
    with pytest.raises(ar.AgentError, match="max_tokens must be set"):
        make(tmp_path, cfg=config(max_tokens=None)).run("propose", MSGS)


def test_timeout_is_not_retried(monkeypatch):
    import urllib.request

    calls = []

    def urlopen(req, timeout):
        calls.append(req)
        raise TimeoutError("read timed out")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    with pytest.raises(ar.AgentError, match="not retried"):
        ar.http_transport("https://x.invalid/v1/chat/completions", {}, {})
    assert len(calls) == 1


def test_connection_refused_is_retried(monkeypatch):
    import urllib.error
    import urllib.request

    calls = []

    def urlopen(req, timeout):
        calls.append(req)
        raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(ar.time, "sleep", lambda s: None)
    with pytest.raises(ar.AgentError, match="unreachable"):
        ar.http_transport("https://x.invalid/v1/chat/completions", {}, {})
    assert len(calls) == 3


def test_temperature_is_sent_only_when_the_role_sets_it(tmp_path):
    """Some models reject any non-default sampling value (Dec 2026 config)."""
    cfg = config()
    del cfg["roles"]["propose"]["temperature"]
    t = FakeTransport()
    make(tmp_path, transport=t, cfg=cfg).run("propose", MSGS)
    assert "temperature" not in t.calls[0][2]
    t2 = FakeTransport()
    make(tmp_path / "b", transport=t2).run("propose", MSGS)
    assert t2.calls[0][2]["temperature"] == 0.7


def test_two_providers_on_one_endpoint_are_not_called_different_vendors(tmp_path):
    cfg = config()
    cfg["providers"]["secondary"]["base_url"] = cfg["providers"]["primary"]["base_url"]
    route = make(tmp_path, env={"KEY_A": SECRET, "KEY_B": SECRET}, cfg=cfg).route("solver_c")
    assert route.label == "same vendor, different model" and route.model == "model-b"


@pytest.mark.parametrize(
    ("text", "finish", "why"),
    [
        ("", "stop", "empty"),
        ("FILE: conftest.py\n<<<<<<< SEARCH\n", "content_filter", "refused"),
        ("half an ans", "length", "cut off at max_tokens"),
    ],
    ids=["empty", "refused-mid-reply", "cut-off"],
)
def test_a_truncated_or_empty_reply_is_logged_but_never_cached(tmp_path, text, finish, why):
    """First live run: thinking used every output token and the reply was empty; caching it
    would replay the failure forever."""

    class Cut(FakeTransport):
        def __call__(self, url, headers, body):
            self.calls.append((url, headers, body))
            return {
                "choices": [{"message": {"content": text}, "finish_reason": finish}],
                "usage": self.usage,
            }

    run = make(tmp_path, transport=Cut())
    with pytest.raises(ar.AgentError, match=why) as exc:
        run.run("propose", MSGS)
    assert isinstance(exc.value, ar.EmptyReply) == (finish != "length")
    assert list((tmp_path / "cache" / "llm").glob("*.json")) == []
    row = json.loads((tmp_path / "reports" / "cost.jsonl").read_text())  # the spend still counts
    assert (row["finish_reason"], row["refusal"]) == (finish, None)


def test_spend_recorded_with_a_manual_fix_counts_toward_the_budget(tmp_path):
    """8.8: the hand-added cost moved to reports/manual_fixes.jsonl; the budget still counts it."""
    run = make(tmp_path)
    run.run("propose", MSGS)
    logged = json.loads((tmp_path / "reports" / "cost.jsonl").read_text())
    assert logged["source"] == "runner"
    (tmp_path / "reports" / "manual_fixes.jsonl").write_text('{"cost_usd": 0.5, "file": "x"}\n')
    assert run.spent_usd() == pytest.approx(logged["cost_usd"] + 0.5)


def test_replay_without_keys_finds_a_reply_cached_under_the_roles_own_provider(tmp_path):
    """The live run had both keys, so solver_c was cached under `secondary`; replay runs with no
    keys and route() then picks the fallback. Replay must still find it (reproduce missed it)."""
    live = make(tmp_path, env={"KEY_A": SECRET, "KEY_B": "kb"}).run("solver_c", MSGS)
    t = FakeTransport()
    replayed = make(tmp_path, t, env={}, replay=True).run("solver_c", MSGS)
    assert replayed.cached and replayed.text == live.text and t.calls == []
    assert replayed.cache_key == live.cache_key and replayed.provider == "secondary"


def test_a_call_in_flight_reserves_its_estimate_against_the_budget(tmp_path):
    """Parallel card workers share one runner: a second call made while the first is still in
    flight sees the first's estimate as spent, so together they cannot overspend."""
    probe = make(tmp_path / "probe")
    params = probe.params("propose")
    one = probe.estimate_usd("model-a", MSGS, params)
    other = [{"role": "user", "content": "propose another"}]
    budget = str(one + probe.estimate_usd("model-a", other, params) * 0.5)
    inner = {}

    class Reentrant(FakeTransport):
        def __call__(self, url, headers, body):
            if not inner:  # the second worker's call starts while this one is in flight
                with pytest.raises(ar.BudgetExceeded) as exc:
                    runner.run("propose", other)
                inner["error"] = str(exc.value)
            return super().__call__(url, headers, body)

    runner = make(tmp_path, Reentrant(), env={"KEY_A": SECRET, "FACTORY_BUDGET_USD": budget})
    runner.run("propose", MSGS)
    assert "exceeds" in inner["error"]
    assert runner._reserved == 0  # released once the call is logged


def test_a_timed_out_call_is_cached_as_timed_out_and_replays_the_same_way(tmp_path):
    """A stalled call is never resent (it may have been billed); its cache marker makes a replay,
    and a later live run, fail that call the same way, so a card it rejects is rejected again."""

    def stall(url, headers, body):
        raise ar.AgentTimeout("timed out")

    with pytest.raises(ar.AgentTimeout):
        make(tmp_path, stall).run("propose", MSGS)
    t = FakeTransport()
    for runner in (make(tmp_path, t), make(tmp_path, t, env={}, replay=True)):
        with pytest.raises(ar.AgentTimeout, match="timed out when it was made"):
            runner.run("propose", MSGS)
        assert len(runner.used) == 1
    assert t.calls == []


def test_a_time_limit_stops_paid_calls_like_the_budget(tmp_path):
    """FACTORY_STOP_AT ends a live run cleanly (what shipped is still selected); cached replies
    are still served."""
    t = FakeTransport()
    make(tmp_path, t).run("propose", MSGS)
    late = make(tmp_path, t, env={"KEY_A": SECRET, "FACTORY_STOP_AT": "1"})
    assert late.run("propose", MSGS).cached
    with pytest.raises(ar.BudgetExceeded, match="time limit"):
        late.run("propose", [{"role": "user", "content": "new"}])
    assert len(t.calls) == 1

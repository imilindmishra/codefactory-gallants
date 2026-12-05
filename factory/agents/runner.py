"""AgentRunner: the one interface every model call goes through.

Any OpenAI-compatible `/chat/completions` endpoint works; base URL, API key variable and model
IDs come from factory.toml. Every call is cached under cache/llm/ by the SHA-256 of its model,
messages and parameters; each paid call is logged to reports/cost.jsonl (cache hits are free and
not logged, so replaying never changes the log). Paid calls stop when the logged cost
reaches the budget (FACTORY_BUDGET_USD, else [budget].usd), which is recorded in BLOCKED.md.
Replay mode (FACTORY_REPLAY=1, or FakeAgentRunner) answers from the cache only and never
touches the network.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

Transport = Callable[[str, dict, dict], dict]  # (url, headers, body) -> response JSON


class AgentError(Exception):
    """Configuration or call failure; the message never contains a secret."""


class CacheMiss(AgentError):
    pass


class BudgetExceeded(AgentError):
    pass


class AgentTimeout(AgentError):
    """The provider never answered in time. The call is recorded in the cache as timed out, so
    a replay (and a later live run) fails the same call the same way instead of resending it."""


class EmptyReply(AgentError):
    pass


@dataclass(frozen=True)
class Route:
    role: str
    provider: str
    base_url: str
    api_key_env: str
    model: str
    label: str  # e.g. "primary", or for agent C "different vendor" / "same vendor, other model"


@dataclass(frozen=True)
class AgentResult:
    text: str
    model: str
    provider: str
    label: str
    cached: bool
    cost_usd: float
    cache_key: str


def http_transport(url: str, headers: dict, body: dict, attempts: int = 3) -> dict:
    """POST JSON with retries on rate limits and server errors."""
    data = json.dumps(body).encode()
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            # A long reply (32k output tokens) can take more than 10 minutes.
            with urllib.request.urlopen(req, timeout=1200) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                time.sleep(2**attempt * 5)
                continue
            raise AgentError(f"{url} answered HTTP {exc.code}") from None
        except TimeoutError:
            # The request may have reached the provider and been billed: never resend it.
            raise AgentTimeout(f"{url} timed out; not retried (it may have been billed)") from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError | socket.timeout):
                raise AgentTimeout(
                    f"{url} timed out; not retried (it may have been billed)"
                ) from None
            if attempt + 1 < attempts:  # connection never made: safe to retry
                time.sleep(2**attempt * 5)
                continue
            raise AgentError(f"{url} unreachable: {exc.reason}") from None
    raise AgentError(f"{url}: no answer after {attempts} attempts")


def cache_key(route: Route, messages: list[dict], params: dict) -> str:
    """Provider and endpoint are part of the key: the same model name at another endpoint is a
    different model (agent C's vendor label depends on it)."""
    blob = json.dumps(
        {
            "provider": route.provider,
            "base_url": route.base_url,
            "model": route.model,
            "messages": messages,
            "params": params,
        },
        sort_keys=True,
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def reply_end(response) -> dict:
    try:
        choice = response["choices"][0]
        return {
            "finish_reason": choice.get("finish_reason"),
            "refusal": choice["message"].get("refusal"),
        }
    except (KeyError, IndexError, TypeError, AttributeError):
        return {"finish_reason": None, "refusal": None}


class AgentRunner:
    def __init__(
        self,
        root: Path,
        config: dict,
        *,
        transport: Transport = http_transport,
        replay: bool | None = None,
        cache_dir: Path | None = None,
        env: dict | None = None,
    ):
        self.root = root
        self.config = config
        self.transport = transport
        self.env = os.environ if env is None else env
        self.replay = self.env.get("FACTORY_REPLAY") == "1" if replay is None else replay
        self.cache_dir = cache_dir or root / "cache" / "llm"
        self.cost_log = root / "reports" / "cost.jsonl"
        # What produced this run's outputs; written into the ledger and every package.
        self.kind = "replay" if self.replay else "live"
        # Every cache entry this runner read or wrote: the replay data the run's results rest
        # on (generate records them with their hashes; make verify checks each is committed).
        self.used: list[Path] = []
        # Parallel card workers (`[generate] workers`) share this runner: the budget check reserves
        # each call's estimate under a lock, so calls in flight together cannot overspend.
        self._lock = threading.Lock()
        self._reserved = 0.0

    # -- configuration -------------------------------------------------------------------
    def route(self, role: str, keyed: bool | None = None) -> Route:
        """keyed: whether the role's own provider has its key (None: read the environment)."""
        roles = self.config.get("roles", {})
        if role not in roles:
            raise AgentError(f"no [roles.{role}] in factory.toml")
        spec = roles[role]
        provider, model, label = spec["provider"], spec.get("model", ""), spec["provider"]
        if "fallback_provider" in spec:
            key_env = self.config["providers"][provider]["api_key_env"]
            if self.env.get(key_env) if keyed is None else keyed:
                providers = self.config["providers"]
                same = (
                    providers[provider]["base_url"]
                    == providers[spec["fallback_provider"]]["base_url"]
                )
                label = "same vendor, different model" if same else "different vendor"
            else:
                provider, model = spec["fallback_provider"], spec.get("fallback_model", "")
                label = "same vendor, different model"
        prov = self.config["providers"][provider]
        return Route(
            role, provider, prov["base_url"].rstrip("/"), prov["api_key_env"], model, label
        )

    def params(self, role: str) -> dict:
        spec = self.config["roles"][role]
        # Sent only when the role sets it: some models reject any non-default sampling value.
        sampling = {"temperature": spec["temperature"]} if "temperature" in spec else {}
        return sampling | {"max_tokens": spec.get("max_tokens")}

    def budget_usd(self) -> float:
        raw = self.env.get("FACTORY_BUDGET_USD")
        try:
            value = float(raw) if raw else float(self.config.get("budget", {}).get("usd", 0.0))
        except ValueError:
            raise AgentError(f"budget {raw!r} is not a number") from None
        if not math.isfinite(value) or value < 0:
            raise AgentError(f"budget must be a finite, non-negative number of USD, not {value}")
        return value

    def estimate_usd(self, model: str, messages: list[dict], params: dict) -> float:
        """An upper bound for one call: about 1 token per 2 bytes of request (real tokenizers
        average 3-4), plus every output token max_tokens allows, at the model's prices."""
        if not params.get("max_tokens"):
            raise AgentError("max_tokens must be set for every role so the budget can be enforced")
        prompt_tokens = math.ceil(len(json.dumps(messages).encode()) / 2)
        usage = {"prompt_tokens": prompt_tokens, "completion_tokens": params["max_tokens"]}
        return self.price(model, usage)

    def spent_usd(self) -> float:
        """Everything paid so far (`evidence.spend`): the cost log plus spend recorded with a
        manual fix. A row that is not a finite, non-negative cost stops the run: the budget
        cannot be enforced over it."""
        from factory.evidence import spend

        try:
            return spend.total(self.cost_log.parent)
        except spend.SpendError as exc:
            raise AgentError(f"spend log unreadable, budget not enforceable: {exc}") from None

    def price(self, model: str, usage: dict) -> float:
        prices = self.config.get("prices", {}).get(model)
        if prices is None:
            raise AgentError(f'no [prices."{model}"] in factory.toml; budget cannot be enforced')
        return (
            usage.get("prompt_tokens", 0) * prices["input_usd_per_mtok"]
            + usage.get("completion_tokens", 0) * prices["output_usd_per_mtok"]
        ) / 1e6

    # -- calls ---------------------------------------------------------------------------
    def run(self, role: str, messages: list[dict]) -> AgentResult:
        params = self.params(role)
        route = self.route(role)
        key = cache_key(route, messages, params)
        entry_path = self.cache_dir / f"{key}.json"
        if self.replay and not entry_path.exists():
            # The live run's route depended on which keys it had; replay runs with none, so
            # look under the role's own provider too (the fallback is what route() picks).
            own = self.route(role, keyed=True)
            own_key = cache_key(own, messages, params)
            if (self.cache_dir / f"{own_key}.json").exists():
                route, key, entry_path = own, own_key, self.cache_dir / f"{own_key}.json"
        if entry_path.exists():
            self.used.append(entry_path)
            entry = json.loads(entry_path.read_text())
            if entry.get("timed_out"):
                raise AgentTimeout(
                    f"role {role}: this call timed out when it was made (key {key[:12]})"
                )
            return AgentResult(
                entry["text"], route.model, route.provider, route.label, True, 0.0, key
            )
        if self.replay:
            raise CacheMiss(f"replay mode: no cached answer for role {role} (key {key[:12]})")
        if not route.model:
            field = "fallback_model" if route.label.startswith("same vendor") else "model"
            raise AgentError(f"set [roles.{role}].{field} in factory.toml")
        if route.model not in self.config.get("prices", {}):
            raise AgentError(f'no [prices."{route.model}"] in factory.toml; budget unenforceable')
        api_key = self.env.get(route.api_key_env)
        if not api_key:
            raise AgentError(f"environment variable {route.api_key_env} is not set")
        estimate = self.estimate_usd(route.model, messages, params)
        stop_at = self.env.get("FACTORY_STOP_AT")  # epoch seconds: a time limit, like the budget
        if stop_at and time.time() > float(stop_at):
            self._record_budget_stop()
            raise BudgetExceeded(
                f"time limit FACTORY_STOP_AT={stop_at} reached; no more paid calls"
            )
        with self._lock:
            spent, budget = self.spent_usd() + self._reserved, self.budget_usd()
            if spent + estimate > budget:
                self._record_budget_stop()
                raise BudgetExceeded(
                    f"spent {spent:.2f} + this call up to {estimate:.2f} exceeds {budget:.2f} USD"
                )
            self._reserved += estimate
        try:
            body = {"model": route.model, "messages": messages, **params}
            headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
            try:
                response = self.transport(f"{route.base_url}/chat/completions", headers, body)
            except AgentTimeout:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                marker = {"role": role, "model": route.model, "messages": messages}
                marker |= {"params": params, "timed_out": True}
                entry_path.write_text(json.dumps(marker, indent=1, sort_keys=True) + "\n")
                self.used.append(entry_path)
                raise
            # Log what the provider billed before anything else can fail.
            usage = response.get("usage", {}) if isinstance(response, dict) else {}
            cost = self.price(route.model, usage)
            end = reply_end(response)
            with self._lock:
                self._log_cost(role, route, key, cost, usage, end)
        finally:
            with self._lock:
                self._reserved -= estimate
        try:
            choice = response["choices"][0]
            text = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise AgentError(f"unexpected response shape from {route.base_url}") from None
        # A reply cut off at max_tokens (thinking counts toward it) is never cached: replaying a
        # truncated or empty answer would repeat the failure forever.
        tokens = usage.get("completion_tokens")
        if choice.get("finish_reason") == "length":
            raise AgentError(
                f"role {role}: reply cut off at max_tokens ({tokens} output tokens);"
                f" raise [roles.{role}].max_tokens"
            )
        if choice.get("finish_reason") == "content_filter" or not (text or "").strip():
            raise EmptyReply(
                f"role {role}: reply empty or refused ({tokens} output tokens,"
                f" finish_reason {end['finish_reason']}, refusal {end['refusal']!r})"
            )
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        entry = {
            "role": role,
            "model": route.model,
            "messages": messages,
            "params": params,
            "text": text,
            "usage": usage,
        }
        entry_path.write_text(json.dumps(entry, indent=1, sort_keys=True) + "\n")
        self.used.append(entry_path)
        return AgentResult(text, route.model, route.provider, route.label, False, cost, key)

    def _log_cost(
        self, role: str, route: Route, key: str, cost: float, usage: dict, end: dict
    ) -> None:
        """Only paid calls are logged: cache hits cost nothing, and replaying must not change
        the log (make verify replays from cache and must leave the tree clean)."""
        self.cost_log.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "role": role,
            "provider": route.provider,
            "model": route.model,
            "label": route.label,
            "cost_usd": cost,
            "usage": usage,
            "cache_key": key,
            "source": "runner",  # which code wrote the row; cost.jsonl is machine-written only
        } | end
        with self.cost_log.open("a") as f:
            f.write(json.dumps(line, sort_keys=True) + "\n")

    def _record_budget_stop(self) -> None:
        blocked = self.root / "BLOCKED.md"
        marker = "## Budget reached (FACTORY_BUDGET_USD)"
        text = blocked.read_text() if blocked.exists() else "# BLOCKED\n"
        if marker not in text:
            blocked.write_text(
                text.rstrip("\n") + f"\n\n{marker}\n- Paid model calls stopped at "
                f"{self.spent_usd():.2f} USD (budget {self.budget_usd():.2f}). A human must raise "
                "FACTORY_BUDGET_USD or accept the work done so far.\n"
            )


def FakeAgentRunner(root: Path, config: dict, fixtures: Path) -> AgentRunner:
    """Answers only from recorded fixture outputs (cache entries); never calls a network."""

    def refuse(url: str, headers: dict, body: dict) -> dict:
        raise AgentError("FakeAgentRunner never calls a network")

    runner = AgentRunner(root, config, transport=refuse, replay=True, cache_dir=fixtures, env={})
    runner.kind = "fake"
    return runner


def record_fixture(
    fixtures: Path, config: dict, role: str, messages: list[dict], text: str
) -> Path:
    """Write the recorded output FakeAgentRunner will return for exactly this request."""
    runner = AgentRunner(Path("."), config, replay=True, cache_dir=fixtures, env={})
    route, params = runner.route(role), runner.params(role)
    path = fixtures / f"{cache_key(route, messages, params)}.json"
    fixtures.mkdir(parents=True, exist_ok=True)
    entry = {
        "role": role,
        "model": route.model,
        "messages": messages,
        "params": params,
        "text": text,
        "usage": {},
        "recorded": True,
    }
    path.write_text(json.dumps(entry, indent=1, sort_keys=True) + "\n")
    return path


class ScriptedRunner:
    """Plays back hand-written replies per role, in order. For demonstrating the pipeline
    without a model only: everything it produces is labelled `scripted` and is never shipped."""

    kind = "scripted"

    def __init__(self, replies: dict[str, list[str]]):
        self.replies = {role: list(texts) for role, texts in replies.items()}

    def run(self, role: str, messages: list[dict]) -> AgentResult:
        queue = self.replies.get(role) or []
        if not queue:
            raise CacheMiss(f"scripted run has no reply left for role {role}")
        text = queue.pop(0)
        key = hashlib.sha256(json.dumps([role, messages]).encode()).hexdigest()
        return AgentResult(text, "scripted", "scripted", "scripted", False, 0.0, key)


_VOLATILE = (
    (re.compile(r"\b\d+(?:\.\d+)?s\b(?=\W*(?:=+)?\s*$)", re.M), "<t>s"),  # pytest "in 0.07s"
    (re.compile(r"\bin \d+(?:\.\d+)?s\b"), "in <t>s"),
    (re.compile(r"\b0x[0-9a-fA-F]{6,}\b"), "0x<addr>"),
    (re.compile(r"/tmp/[^\s'\"\]):,]+"), "/tmp/<tmp>"),
    (re.compile(r"\bpytest-of-[\w.-]+/pytest-\d+"), "pytest-of-<user>/pytest-<n>"),
)


def stable_text(text: str) -> str:
    """Tool output with run-specific detail (timings, memory addresses, temp paths) replaced,
    so a prompt built from it, and so its cache key, is the same on every run."""
    for pattern, replacement in _VOLATILE:
        text = pattern.sub(replacement, text)
    return text

"""Model access layer.

- One backend per provider family (Anthropic native SDK; OpenAI-compatible
  HTTP for OpenAI/Gemini/Groq; a Mock backend so the app runs without any key).
- Every call is logged to `llm_calls` with tokens, cost, latency, success.
- Failure simulation (admin toggle) raises before the network call so the
  demo can show recovery: primary model -> fast model -> safe canned reply.
"""
import json
import re
import time

import httpx

from . import config, db


MAX_RETRY_WAIT_S = float(config.os.getenv("LLM_MAX_RETRY_WAIT_S", "10"))


class LLMError(Exception):
    pass


def _cost(model, tin, tout, cache_read=0, cache_write=0):
    pin, pout = config.MODEL_PRICES.get(model, (0.0, 0.0))
    return (tin * pin + tout * pout + cache_read * pin * 0.1 + cache_write * pin * 1.25) / 1_000_000


def log_call(purpose, model, tin, tout, latency_ms, success, error=None, is_fallback=False, cost=None):
    db.ex(
        "INSERT INTO llm_calls(purpose,provider,model,input_tokens,output_tokens,cost_usd,latency_ms,success,error,is_fallback,created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (purpose, config.PROVIDER, model, tin, tout, cost if cost is not None else _cost(model, tin, tout),
         latency_ms, int(success), error, int(is_fallback), db.now_iso()),
    )


def check_simulated_failure(tier: str):
    mode = db.get_setting("simulate_failure", "none")
    if mode == "all" or (mode == "primary" and tier == "primary"):
        raise LLMError(f"Simulated outage ({mode}) for {tier} model")


class TurnResult:
    """Provider-neutral view of one model response."""

    def __init__(self, native_assistant, text, tool_calls, model):
        self.native_assistant = native_assistant  # message to append to native history
        self.text = text
        self.tool_calls = tool_calls  # list of (id, name, input_dict)
        self.model = model


def extract_json(text: str):
    """Parse the first JSON object in a model reply (tolerates code fences)."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise LLMError("No JSON in model output")
    return json.loads(m.group(0))


# --------------------------------------------------------------------------- Anthropic

class AnthropicBackend:
    def __init__(self):
        import anthropic
        self.anthropic = anthropic
        self.client = anthropic.Anthropic(timeout=45.0, max_retries=2)

    def user_message(self, text):
        return {"role": "user", "content": text}

    def tool_results_messages(self, results):
        # All results for one assistant turn go back in ONE user message.
        return [{"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": content, **({"is_error": True} if err else {})}
            for tid, content, err in results]}]

    def _create(self, model, purpose, is_fallback, **kwargs):
        a = self.anthropic
        t0 = time.time()
        try:
            if model.startswith(("claude-opus", "claude-sonnet", "claude-fable")):
                # Server-side refusal fallback: if the primary declines, the API
                # re-runs on a fallback model inside the same call.
                resp = self.client.beta.messages.create(
                    model=model, betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
            else:
                resp = self.client.messages.create(model=model, **kwargs)
        except a.AuthenticationError as e:
            log_call(purpose, model, 0, 0, int((time.time() - t0) * 1000), False, "auth_error", is_fallback)
            raise LLMError(f"Authentication failed: {e.message}")
        except a.RateLimitError:
            log_call(purpose, model, 0, 0, int((time.time() - t0) * 1000), False, "rate_limited", is_fallback)
            raise LLMError("Rate limited")
        except a.APIStatusError as e:
            log_call(purpose, model, 0, 0, int((time.time() - t0) * 1000), False, f"http_{e.status_code}", is_fallback)
            raise LLMError(f"API error {e.status_code}: {e.message}")
        except a.APIConnectionError:
            log_call(purpose, model, 0, 0, int((time.time() - t0) * 1000), False, "connection_error", is_fallback)
            raise LLMError("Connection error")
        latency = int((time.time() - t0) * 1000)
        u = resp.usage
        cr = getattr(u, "cache_read_input_tokens", 0) or 0
        cw = getattr(u, "cache_creation_input_tokens", 0) or 0
        cost = _cost(model, u.input_tokens, u.output_tokens, cr, cw)
        if resp.stop_reason == "refusal":
            log_call(purpose, model, u.input_tokens, u.output_tokens, latency, False, "refusal", is_fallback, cost)
            raise LLMError("Model refused")
        log_call(purpose, model, u.input_tokens + cr + cw, u.output_tokens, latency, True, None, is_fallback, cost)
        return resp

    def turn(self, system, native_messages, tools, model, purpose, is_fallback=False):
        kwargs = dict(
            max_tokens=8000,
            system=system,
            messages=native_messages,
            tools=tools,
            cache_control={"type": "ephemeral"},
            output_config={"effort": config.CHAT_EFFORT},
        )
        resp = self._create(model, purpose, is_fallback, **kwargs)
        # Keep every block (incl. thinking) unchanged in history.
        content = [b.model_dump(mode="json", exclude_none=True) for b in resp.content]
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        calls = [(b.id, b.name, b.input) for b in resp.content if b.type == "tool_use"]
        return TurnResult({"role": "assistant", "content": content}, text, calls, resp.model)

    def complete(self, system, prompt, model, purpose, max_tokens=4000, is_fallback=False):
        resp = self._create(model, purpose, is_fallback, max_tokens=max_tokens, system=system,
                            messages=[{"role": "user", "content": prompt}],
                            output_config={"effort": "low"})
        return "".join(b.text for b in resp.content if b.type == "text").strip()


# --------------------------------------------------------------------------- OpenAI-compatible

class OpenAICompatBackend:
    def __init__(self, provider):
        if provider == "gemini":
            self.base = "https://generativelanguage.googleapis.com/v1beta/openai"
            self.key = config.os.getenv("GEMINI_API_KEY")
        elif provider == "groq":
            self.base = "https://api.groq.com/openai/v1"
            self.key = config.os.getenv("GROQ_API_KEY")
        else:
            self.base = config.os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
            self.key = config.os.getenv("OPENAI_API_KEY")
        self.http = httpx.Client(timeout=45.0)

    def user_message(self, text):
        return {"role": "user", "content": text}

    def tool_results_messages(self, results):
        return [{"role": "tool", "tool_call_id": tid, "content": content} for tid, content, _ in results]

    def _post(self, body, model, purpose, is_fallback):
        t0 = time.time()
        last = None
        for attempt in range(3):
            try:
                r = self.http.post(f"{self.base}/chat/completions", json=body,
                                   headers={"Authorization": f"Bearer {self.key}"})
                if r.status_code in (429, 500, 502, 503, 504):
                    last = f"http_{r.status_code}"
                    # Rate limits: wait as long as the provider asks (Retry-After), capped so a
                    # live chat isn't stuck; the caller then falls back to the other model.
                    try:
                        wait = float(r.headers.get("retry-after", ""))
                    except ValueError:
                        wait = 1.5 * (attempt + 1)
                    time.sleep(min(max(wait, 0.5), MAX_RETRY_WAIT_S))
                    continue
                if r.status_code == 400 and "tool_use_failed" in r.text and attempt < 2:
                    # Groq rejects a malformed tool call from the model; a fresh sample usually works.
                    last = "http_400_tool_use_failed"
                    continue
                if r.status_code >= 400:
                    log_call(purpose, model, 0, 0, int((time.time() - t0) * 1000), False,
                             f"http_{r.status_code}: {r.text[:160]}", is_fallback)
                    raise LLMError(f"API error {r.status_code}: {r.text[:200]}")
                data = r.json()
                u = data.get("usage", {})
                log_call(purpose, model, u.get("prompt_tokens", 0), u.get("completion_tokens", 0),
                         int((time.time() - t0) * 1000), True, None, is_fallback)
                return data
            except httpx.HTTPError as e:
                last = type(e).__name__
                time.sleep(1.5 * (attempt + 1))
        log_call(purpose, model, 0, 0, int((time.time() - t0) * 1000), False, last, is_fallback)
        raise LLMError(f"Request failed after retries: {last}")

    def turn(self, system, native_messages, tools, model, purpose, is_fallback=False):
        oa_tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                       "parameters": t["input_schema"]}} for t in tools]
        body = {"model": model, "messages": [{"role": "system", "content": system}] + native_messages,
                "tools": oa_tools}
        data = self._post(body, model, purpose, is_fallback)
        msg = data["choices"][0]["message"]
        calls = []
        for tc in msg.get("tool_calls") or []:
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except ValueError:
                args = {}
            calls.append((tc["id"], tc["function"]["name"], args))
        native = {"role": "assistant", "content": msg.get("content") or ""}
        if msg.get("tool_calls"):
            native["tool_calls"] = msg["tool_calls"]
        return TurnResult(native, (msg.get("content") or "").strip(), calls, model)

    def complete(self, system, prompt, model, purpose, max_tokens=4000, is_fallback=False):
        body = {"model": model, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        data = self._post(body, model, purpose, is_fallback)
        return (data["choices"][0]["message"].get("content") or "").strip()


# --------------------------------------------------------------------------- Mock

class MockBackend:
    """Lets the whole app run with no API key (UI, reports, follow-ups).
    Replies are clearly marked; set a real key for actual AI behaviour."""

    def user_message(self, text):
        return {"role": "user", "content": text}

    def tool_results_messages(self, results):
        return [{"role": "user", "content": "[tool results] " + "; ".join(c for _, c, _ in results)}]

    def turn(self, system, native_messages, tools, model, purpose, is_fallback=False):
        last = native_messages[-1]["content"] if native_messages else ""
        log_call(purpose, model, 0, 0, 5, True, None, is_fallback)
        if isinstance(last, str) and last.startswith("[tool results]"):
            return TurnResult({"role": "assistant", "content": "ok"}, "(mock) Thanks! I've noted that.", [], model)
        text = last if isinstance(last, str) else ""
        calls = []
        if re.search(r"\b(stop|unsubscribe|don't contact|do not contact)\b", text, re.I):
            calls.append(("m1", "set_communication_preferences", {"opt_out": True, "reason": text[:80]}))
        elif re.search(r"\b(price|cost|pricing)\b", text, re.I):
            calls.append(("m1", "get_pricing", {}))
        if calls:
            return TurnResult({"role": "assistant", "content": "calling tools"}, "", calls, model)
        return TurnResult({"role": "assistant", "content": "mock"},
                          "(mock mode - add an API key in .env for real AI) Tell me about your team and what you use today for sales tracking?",
                          [], model)

    def complete(self, system, prompt, model, purpose, max_tokens=4000, is_fallback=False):
        log_call(purpose, model, 0, 0, 5, True, None, is_fallback)
        raise LLMError("Mock backend has no text generation; using rule-based fallback")


_backend = None


def backend():
    global _backend
    if _backend is None:
        if config.PROVIDER == "anthropic":
            _backend = AnthropicBackend()
        elif config.PROVIDER in ("openai", "gemini", "groq"):
            _backend = OpenAICompatBackend(config.PROVIDER)
        else:
            _backend = MockBackend()
    return _backend


def complete_with_fallback(system, prompt, purpose, max_tokens=4000, tier="fast"):
    """Text completion for back-office jobs. Tries the requested tier, then the
    other tier. Raises LLMError if both fail (callers have rule-based fallbacks)."""
    order = [tier, "primary" if tier == "fast" else "fast"]
    last = None
    for i, t in enumerate(order):
        try:
            check_simulated_failure(t)
            return backend().complete(system, prompt, config.MODELS[t], purpose, max_tokens, is_fallback=i > 0)
        except LLMError as e:
            last = e
    raise LLMError(str(last))


def complete_json(system, prompt, purpose, max_tokens=3000, tier="fast"):
    text = complete_with_fallback(system + "\nRespond with ONLY a valid JSON object, no prose.", prompt,
                                  purpose, max_tokens, tier)
    try:
        return extract_json(text)
    except (ValueError, LLMError):
        text = complete_with_fallback(system + "\nRespond with ONLY a valid JSON object, no prose, no code fences.",
                                      prompt + "\n\nYour previous answer was not valid JSON. Return only JSON.",
                                      purpose, max_tokens, tier)
        return extract_json(text)

"""Provider client. Default (frozen benchmark): OpenRouter (Jason's key,
$50 limit) through the Muse connector surrogate; raw key never enters
this process.

Hosted deployment switch: CLAUSETRACE_PROVIDER=nebius routes extraction and
answers to Nebius Token Factory (OpenAI-compatible,
https://api.tokenfactory.eu-south1.nebius.com/v1, model
deepseek-ai/DeepSeek-V4.1-Flash-1017-fast) with the key read from env
NEBIUS_API_KEY (never printed, logged or committed). Embeddings are not
available under Nebius: the hosted graph live-ask path does not need them,
and embed_texts raises a clear error there (vector baseline not hosted).

History: direct Gemini key was free-tier (429 at scale, 2026-12-14 21:56 WAT);
Jason redirected to OpenRouter serving the same google/gemini-3.1-flash-lite
model. Module name kept to avoid churn; interface unchanged.

Usage ledger + hard spend cap: every call records tokens and cost (OpenRouter
reports actual usage.cost; list-price estimate is the fallback). Calls refuse
to start once the ledger reaches the cap.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
try:
    from dynamic_credentials import add_surrogate_to_request  # noqa: E402
except ImportError:  # hosted VPS: Nebius env-key path needs no surrogate
    add_surrogate_to_request = None  # type: ignore[assignment]

from . import config  # noqa: E402

HOST = "openrouter.ai"
BASE = f"https://{HOST}/api/v1"


def _sanitize_no_proxy() -> None:
    for var in ("NO_PROXY", "no_proxy"):
        val = os.environ.get(var)
        if val:
            os.environ[var] = ",".join(p for p in val.split(",") if "[" not in p)


_sanitize_no_proxy()


class SpendCapExceeded(RuntimeError):
    pass


@dataclass
class Ledger:
    cap_usd: float = config.SPEND_CAP_USD
    spent_usd: float = 0.0
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    embed_tokens: int = 0
    by_purpose: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def check(self) -> None:
        with self._lock:
            if self.spent_usd >= self.cap_usd:
                raise SpendCapExceeded(
                    f"spend cap ${self.cap_usd:.2f} reached (ledger ${self.spent_usd:.4f})")

    def record(self, purpose: str, in_tok: int, out_tok: int, embed_tok: int = 0,
               actual_cost: float | None = None) -> float:
        cost = actual_cost if actual_cost is not None else (
            in_tok * config.PRICE_IN_PER_M + out_tok * config.PRICE_OUT_PER_M
            + embed_tok * config.PRICE_EMBED_PER_M) / 1_000_000
        with self._lock:
            self.spent_usd += cost
            self.calls += 1
            self.input_tokens += in_tok
            self.output_tokens += out_tok
            self.embed_tokens += embed_tok
            p = self.by_purpose.setdefault(purpose, {"calls": 0, "usd": 0.0,
                                                     "in": 0, "out": 0, "embed": 0})
            p["calls"] += 1
            p["usd"] += cost
            p["in"] += in_tok
            p["out"] += out_tok
            p["embed"] += embed_tok
        return cost

    def snapshot(self) -> dict:
        with self._lock:
            return {"cap_usd": self.cap_usd, "spent_usd": round(self.spent_usd, 6),
                    "calls": self.calls, "input_tokens": self.input_tokens,
                    "output_tokens": self.output_tokens, "embed_tokens": self.embed_tokens,
                    "by_purpose": {k: dict(v) for k, v in self.by_purpose.items()},
                    "provider": config.active_provider(),
                    "price_note": ("actual usage.cost from OpenRouter when reported"
                                   if config.active_provider() == "openrouter"
                                   else "list-price estimate; provider reports no cost")}


LEDGER = Ledger()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _post(url: str, payload: dict, timeout: float = 120.0) -> dict:
    headers = {"Content-Type": "application/json",
               "X-Title": "ClauseTrace benchmark"}
    provider = config.active_provider()
    if provider == "nebius":
        key = os.environ.get("NEBIUS_API_KEY", "").strip()
        if not key:
            raise RuntimeError(
                "CLAUSETRACE_PROVIDER=nebius but NEBIUS_API_KEY is not set")
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), method="POST", headers=headers)
    if provider != "nebius":
        if add_surrogate_to_request is None:
            raise RuntimeError("OpenRouter surrogate unavailable in this environment")
        add_surrogate_to_request(req, "custom.openrouter", allowed_hosts=[HOST])
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _post_retry(url: str, payload: dict, timeout: float = 120.0, tries: int = 5) -> dict:
    provider = config.active_provider()
    delay = 2.0
    last = None
    for attempt in range(tries):
        try:
            return _post(url, payload, timeout)
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:500]
            last = RuntimeError(f"{provider} HTTP {e.code}: {body}")
            # Some OpenAI-compatible servers reject response_format; drop it
            # once and rely on the prompt + robust JSON extraction instead.
            if (e.code == 400 and "response_format" in payload
                    and "response_format" in body):
                payload = {k: v for k, v in payload.items()
                           if k != "response_format"}
                continue
            if e.code not in (408, 429, 500, 502, 503) or attempt == tries - 1:
                raise last from e
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = RuntimeError(f"{provider} network error: {e}")
            if attempt == tries - 1:
                raise last from e
        time.sleep(delay)
        delay *= 2
    raise last  # pragma: no cover


def _extract_json(text: str) -> dict:
    """Parse a JSON object, tolerating code fences / surrounding prose."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


def generate_json(system: str, user: str, purpose: str,
                  model: str = config.ANSWER_MODEL,
                  max_output_tokens: int = config.MAX_OUTPUT_TOKENS) -> tuple[dict, dict]:
    """One structured JSON call. Returns (parsed_json, usage_dict)."""
    LEDGER.check()
    provider = config.active_provider()
    if provider == "nebius":
        model = config.active_model()
        # DeepSeek reasons by default and reasoning tokens count against
        # max_tokens; a small cap returns null content. Be generous.
        max_tokens = max(max_output_tokens * 8, 16384)
        url = (os.environ.get("NEBIUS_BASE_URL", config.nebius_base_url)
               .rstrip("/") + "/chat/completions")
    else:
        max_tokens = max_output_tokens
        url = f"{BASE}/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "temperature": config.TEMPERATURE,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    payload["reasoning_effort"] = "minimal"
    if provider != "nebius":
        payload["usage"] = {"include": True}
    t0 = time.time()
    resp = _post_retry(url, payload, timeout=300.0 if provider == "nebius" else 120.0)
    # Reasoning ate the whole budget: one retry with double the cap.
    choice = (resp.get("choices") or [{}])[0]
    if (provider == "nebius" and choice.get("finish_reason") == "length"
            and not (choice.get("message") or {}).get("content")):
        payload["max_tokens"] = max_tokens * 2
        resp = _post_retry(url, payload, timeout=300.0)
        choice = (resp.get("choices") or [{}])[0]
    latency = time.time() - t0
    usage = resp.get("usage", {}) or {}
    in_tok = int(usage.get("prompt_tokens", 0))
    out_tok = int(usage.get("completion_tokens", 0))
    cost = LEDGER.record(purpose, in_tok, out_tok,
                         actual_cost=usage.get("cost"))
    try:
        message = resp["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError(f"{provider} empty response: {json.dumps(resp)[:400]}") from e
    text = message.get("content")
    if not text:
        # Reasoning models may leave content null with the draft in
        # reasoning_content; only accept it if it carries a JSON object.
        reasoning = message.get("reasoning_content") or ""
        if "{" in reasoning:
            text = reasoning
        else:
            raise RuntimeError(
                f"{provider} null content (finish_reason="
                f"{choice.get('finish_reason')}): {json.dumps(resp)[:400]}")
    try:
        parsed = _extract_json(text)
    except Exception:
        if provider != "nebius":
            raise
        # Truncated JSON: reasoning consumed the cap mid-object.
        payload["max_tokens"] = int(payload["max_tokens"]) * 2
        resp = _post_retry(url, payload, timeout=300.0)
        text = resp["choices"][0]["message"].get("content") or ""
        parsed = _extract_json(text)
    return parsed, {"input_tokens": in_tok, "output_tokens": out_tok,
                    "latency_s": round(latency, 3), "cost_usd": cost, "model": model}


def embed_texts(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT",
                purpose: str = "embed") -> list[list[float]]:
    """Batch embeddings via OpenRouter, L2-normalized.

    task_type accepted for interface parity; gemini-embedding-2 on OpenRouter
    is symmetric (no task-type parameter), same handling both sides.
    """
    if config.active_provider() == "nebius":
        raise RuntimeError(
            "embeddings unavailable under CLAUSETRACE_PROVIDER=nebius: "
            "the hosted graph live-ask path does not use embeddings and "
            "the vector baseline is not hosted")
    batches = [[t if t.strip() else "(empty)" for t in texts[i:i + 100]]
               for i in range(0, len(texts), 100)]
    if len(batches) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as ex:
            parts = list(ex.map(lambda b: embed_texts(b, task_type, purpose), batches))
        return [v for part in parts for v in part]
    out: list[list[float]] = []
    for batch in batches:
        LEDGER.check()
        payload = {"model": config.EMBED_MODEL, "input": batch,
                   "dimensions": config.EMBED_DIMS, "encoding_format": "float"}
        resp = _post_retry(f"{BASE}/embeddings", payload)
        usage = resp.get("usage", {}) or {}
        est_tokens = int(usage.get("prompt_tokens", 0)) or sum(
            config.count_tokens(t) for t in batch)
        LEDGER.record(purpose, 0, 0, embed_tok=est_tokens,
                      actual_cost=usage.get("cost"))
        rows = sorted(resp["data"], key=lambda r: r.get("index", 0))
        for row in rows:
            v = row["embedding"]
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
    assert len(out) == len(texts), (len(out), len(texts))
    return out


class SelfGraphGeminiLLM:
    """Custom LLMClient for SelfGraph extraction (async generate -> pydantic).

    Routes through the active provider (OpenRouter surrogate by default,
    Nebius env key when CLAUSETRACE_PROVIDER=nebius) and records cost.
    """
    concurrency = 8
    base_url = None

    def __init__(self, purpose: str = "graph_extraction"):
        self.purpose = purpose
        if config.active_provider() == "nebius":
            self.concurrency = 4  # Nebius ~60 RPM baseline

    async def generate(self, *, system: str, user: str, output):
        schema = output.model_json_schema()
        full_system = (system + "\n\nRespond with a single JSON object matching this "
                       "JSON Schema exactly. No markdown, no commentary.\n"
                       + json.dumps(schema))
        last_err = None
        for attempt in range(2):
            prompt = user if attempt == 0 else (
                user + f"\n\nYour previous reply failed validation: {last_err}. "
                       "Reply again with valid JSON only.")
            parsed, _usage = await asyncio.to_thread(
                generate_json, full_system, prompt, self.purpose,
                config.ANSWER_MODEL, 4096)
            try:
                return output.model_validate(parsed)
            except Exception as e:  # pydantic ValidationError
                last_err = str(e)[:800]
        raise RuntimeError(f"extraction output failed validation twice: {last_err}")

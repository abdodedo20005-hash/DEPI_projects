"""One thin wrapper around the LLM provider. Every module calls THIS, never a vendor SDK directly.

* complete_json(system, user, PydanticModel) -> validated object (retries once with the error message)
* temperature (default 0), timeout, optional disk cache (LLM_CACHE_DIR) for cheap, reproducible evaluations
* providers: anthropic, openai, or ANY OpenAI-compatible service via LLM_BASE_URL (Gemini, Groq, OpenRouter...)
* optional automatic fallback (LLM_FALLBACK_*) and a per-process call cap (LLM_MAX_CALLS) to protect the budget
* LLM_PROVIDER=fake (default) needs no key: register canned answers with FakeLLM.register(...) in tests
* Prompts/answers contain CV text (personal data): they are NEVER logged, only sizes and hashes.
"""
import hashlib
import json
import logging
import re
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import settings

log = logging.getLogger("tawzeef.llm")
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class RateLimitError(LLMError):
    """The provider refused because of a rate limit or an exhausted (daily) quota."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


def is_rate_limit(exc: Exception) -> bool:
    text = str(exc).lower()
    return (getattr(exc, "status_code", None) == 429 or "429" in text or "rate limit" in text or "rate_limit" in text
            or "quota" in text or "resource_exhausted" in text or "too many requests" in text)


def retry_after_seconds(exc: Exception) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    try:
        return float(headers.get("retry-after")) if headers and headers.get("retry-after") else None
    except (TypeError, ValueError):
        return None


def extract_json(text: str) -> dict:
    """Pull one JSON object out of a model answer (tolerates ```json fences, <think> blocks and surrounding prose)."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found in the model answer")
    return json.loads(t[start:end + 1])


class LLMClient(ABC):
    name = "base"
    model = ""

    def __init__(self):
        self.cache_enabled = True
        self._cache: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._n_calls = 0

    def _call(self, system: str, user: str, max_tokens: int) -> str:
        """Every provider request goes through here so the call cap applies to all of them."""
        cap = settings.llm_max_calls
        if cap and self._n_calls >= cap:
            raise LLMError(f"LLM_MAX_CALLS={cap} reached: refusing more calls (raise the cap on purpose if this is expected)")
        self._n_calls += 1
        attempt = 0
        while True:
            try:
                return self._complete(system, user, max_tokens)
            except RateLimitError as exc:
                # short per-minute limits: wait and retry; long waits (daily quota) fail at once so a fallback can take over
                wait = exc.retry_after if exc.retry_after is not None else 5 * (2 ** attempt)
                if attempt >= settings.llm_max_retries or wait > 30:
                    raise
                log.warning("rate limited by %s; waiting %.0fs (attempt %d)", self.name, wait, attempt + 1)
                time.sleep(wait)
                attempt += 1

    @abstractmethod
    def _complete(self, system: str, user: str, max_tokens: int) -> str: ...

    # ---- cache -------------------------------------------------------------------------------
    def _key(self, system: str, user: str, schema: type[BaseModel]) -> str:
        raw = "\x1f".join([self.name, self.model, schema.__name__, system, user])
        return hashlib.sha256(raw.encode()).hexdigest()

    def _cache_get(self, key: str):
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        if settings.llm_cache_dir:
            p = Path(settings.llm_cache_dir) / f"{key}.json"
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
        return None

    def _cache_put(self, key: str, value: dict) -> None:
        with self._lock:
            self._cache[key] = value
        if settings.llm_cache_dir:
            Path(settings.llm_cache_dir).mkdir(parents=True, exist_ok=True)
            (Path(settings.llm_cache_dir) / f"{key}.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    # ---- public API --------------------------------------------------------------------------
    def complete_text(self, system: str, user: str, max_tokens: int = 1500) -> str:
        t0 = time.time()
        out = self._call(system, user, max_tokens)
        log.info("llm text provider=%s in_chars=%d out_chars=%d secs=%.2f", self.name, len(system) + len(user), len(out), time.time() - t0)
        return out

    def complete_json(self, system: str, user: str, schema: type[T], *, max_tokens: int = 2000, retries: int = 1) -> T:
        key = self._key(system, user, schema)
        if self.cache_enabled:
            cached = self._cache_get(key)
            if cached is not None:
                return schema.model_validate(cached)
        instruction = (system + "\n\nReturn ONLY one JSON object that matches this JSON schema. "
                       "No prose, no code fences.\n" + json.dumps(schema.model_json_schema()))
        prompt, last_err = user, None
        for attempt in range(retries + 1):
            t0 = time.time()
            raw = self._call(instruction, prompt, max_tokens)
            log.info("llm json provider=%s schema=%s attempt=%d in_chars=%d out_chars=%d secs=%.2f key=%s",
                     self.name, schema.__name__, attempt, len(instruction) + len(prompt), len(raw), time.time() - t0, key[:8])
            try:
                obj = schema.model_validate(extract_json(raw))
                if self.cache_enabled:
                    self._cache_put(key, obj.model_dump(mode="json"))
                return obj
            except (ValueError, ValidationError) as exc:  # JSONDecodeError and pydantic's ValidationError are ValueErrors
                last_err = exc
                prompt = user + f"\n\nYour previous answer was invalid ({str(exc)[:300]}). Return only valid JSON."
        raise LLMError(f"invalid structured output after {retries + 1} attempts: {str(last_err)[:300]}")


class FakeLLM(LLMClient):
    """Deterministic stand-in for tests/CI/dev. Register an answer per schema name (dict or callable(system, user))."""
    name, model = "fake", "fake"

    def __init__(self, responses: dict[str, object] | None = None):
        super().__init__()
        self.responses: dict[str, object] = dict(responses or {})
        self.calls: list[tuple[str, str]] = []

    def register(self, schema_name: str, payload: object) -> None:
        self.responses[schema_name] = payload

    def _complete(self, system: str, user: str, max_tokens: int) -> str:
        self.calls.append((system, user))
        for name, payload in self.responses.items():
            if name != "__text__" and f'"title": "{name}"' in system:
                out = payload(system, user) if isinstance(payload, Callable) else payload
                return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        if "__text__" in self.responses and '"title"' not in system:
            return str(self.responses["__text__"])
        if '"title"' not in system:
            return "FAKE_LLM_RESPONSE"
        raise LLMError("FakeLLM has no registered response for this schema (use FakeLLM.register)")


class AnthropicLLM(LLMClient):
    name = "anthropic"

    def __init__(self, model: str = "", api_key: str = "", timeout: int = 0, temperature: float | None = 0.0):
        super().__init__()
        # configuration first: a missing key must not be reported as a missing package
        self.model, key = model or settings.llm_model, api_key or settings.llm_api_key
        if not key or not self.model:
            raise LLMError("an API key and a model name are required for the anthropic provider")
        try:
            import anthropic
        except ImportError as exc:
            raise LLMError("pip install anthropic") from exc
        self.temperature = temperature
        self._client = anthropic.Anthropic(api_key=key, timeout=timeout or settings.llm_timeout_s)

    def _complete(self, system: str, user: str, max_tokens: int) -> str:
        kwargs = dict(model=self.model, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}])
        try:
            extra = {} if self.temperature is None else {"temperature": self.temperature}
            msg = self._client.messages.create(**extra, **kwargs)
        except Exception as exc:  # some models reject the temperature parameter: retry once without it
            if is_rate_limit(exc):
                raise RateLimitError(str(exc)[:300], retry_after_seconds(exc)) from exc
            if "temperature" not in str(exc).lower():
                raise LLMError(str(exc)[:300]) from exc
            try:
                msg = self._client.messages.create(**kwargs)
            except Exception as exc2:
                raise (RateLimitError if is_rate_limit(exc2) else LLMError)(str(exc2)[:300]) from exc2
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


class OpenAILLM(LLMClient):
    """OpenAI, and any OpenAI-compatible service (Gemini, Groq, OpenRouter...) through base_url."""
    name = "openai"

    def __init__(self, model: str = "", api_key: str = "", base_url: str = "", timeout: int = 0, temperature: float | None = 0.0):
        super().__init__()
        # configuration first: a missing key must not be reported as a missing package
        self.model, key = model or settings.llm_model, api_key or settings.llm_api_key
        if not key or not self.model:
            raise LLMError("an API key and a model name are required for the openai provider")
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise LLMError("pip install openai") from exc
        self.temperature = temperature
        self._client = OpenAI(api_key=key, base_url=(base_url or settings.llm_base_url or None), timeout=timeout or settings.llm_timeout_s)

    def _complete(self, system: str, user: str, max_tokens: int) -> str:
        kwargs = dict(model=self.model, messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        optional = {}
        if "JSON" in system:
            optional["response_format"] = {"type": "json_object"}
        if settings.llm_reasoning_effort:
            optional["reasoning_effort"] = settings.llm_reasoning_effort
        while True:
            try:
                r = self._client.chat.completions.create(**kwargs, **optional)
                return r.choices[0].message.content or ""
            except Exception as exc:
                if is_rate_limit(exc):
                    raise RateLimitError(str(exc)[:300], retry_after_seconds(exc)) from exc
                # some providers/models reject an optional parameter: drop the one named in the error and retry
                rejected = [k for k in optional if k in str(exc).lower() or (k == "response_format" and "json_object" in str(exc).lower())]
                if not rejected:
                    raise LLMError(str(exc)[:300]) from exc
                for k in rejected:
                    optional.pop(k)


class FallbackLLM(LLMClient):
    """Try the providers in order; move to the next one when a provider raises LLMError (rate limit, outage, no credit...)."""

    def __init__(self, primary: LLMClient, secondary: LLMClient, *rest: LLMClient):
        super().__init__()
        self.chain = [primary, secondary, *rest]
        self.primary, self.secondary = primary, secondary
        self.name = ">".join(c.name for c in self.chain)
        self.model = "|".join(c.model for c in self.chain)
        self.fallback_used = 0

    def _complete(self, system: str, user: str, max_tokens: int) -> str:
        last: Exception | None = None
        for i, client in enumerate(self.chain):
            try:
                return client._call(system, user, max_tokens)
            except LLMError as exc:
                last = exc
                if i + 1 < len(self.chain):
                    self.fallback_used += 1
                    log.warning("LLM %s/%s failed (%s); trying %s", client.name, client.model, str(exc)[:100], self.chain[i + 1].name)
        raise last if isinstance(last, RateLimitError) else LLMError(f"every provider in the chain failed; last error: {str(last)[:200]}")


# Free providers speak the OpenAI protocol: (base_url, settings field for the key, settings field for the model)
PRESETS = {
    "groq": ("https://api.groq.com/openai/v1", "groq_api_key", "groq_model"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini_api_key", "gemini_model"),
    "openrouter": ("https://openrouter.ai/api/v1", "openrouter_api_key", "openrouter_model"),
}


def build_preset(name: str) -> LLMClient:
    if name not in PRESETS:
        raise LLMError(f"unknown preset '{name}' in LLM_PROVIDERS (use: {', '.join(PRESETS)})")
    base_url, key_field, model_field = PRESETS[name]
    key, model = getattr(settings, key_field), getattr(settings, model_field)
    if not key or not model:
        raise LLMError(f"preset '{name}' needs {key_field.upper()} and {model_field.upper()} in .env")
    client = OpenAILLM(model, key, base_url, temperature=settings.temperature)
    client.name = name
    return client


def build_client(provider: str, model: str = "", api_key: str = "", base_url: str = "") -> LLMClient:
    temperature = settings.temperature
    if provider == "fake":
        return _default_fake()
    if provider == "anthropic":
        return AnthropicLLM(model, api_key, temperature=temperature)
    if provider == "openai":
        return OpenAILLM(model, api_key, base_url, temperature=temperature)
    raise LLMError(f"unknown LLM provider '{provider}' (use fake | anthropic | openai)")


def _default_fake() -> "FakeLLM":
    """The dev/demo FakeLLM: reads our sample CVs with simple rules so the whole flow runs without an API key."""
    from app.ingest.fake_parser import fake_extraction

    return FakeLLM({"CVExtraction": fake_extraction})


_client: LLMClient | None = None


def get_llm() -> LLMClient:
    global _client
    if _client is None:
        names = [n.strip().lower() for n in settings.llm_providers.split(",") if n.strip()]
        has_configured_preset = any(
            getattr(settings, PRESETS[name][1]) and getattr(settings, PRESETS[name][2])
            for name in names
            if name in PRESETS
        )
        if names and not (settings.llm_provider == "fake" and settings.llm_fallback_provider == "fake"):
            clients, problems = [], []
            for n in names:
                try:
                    clients.append(build_preset(n))
                except LLMError as exc:
                    problems.append(str(exc))
                    log.warning("skipping provider %s: %s", n, exc)
            if not clients:
                if settings.llm_provider == "fake" and has_configured_preset:
                    _client = build_client("fake")
                    return _client
                raise LLMError("no usable provider in LLM_PROVIDERS: " + "; ".join(problems))
            _client = clients[0] if len(clients) == 1 else FallbackLLM(*clients)
            return _client
        primary = build_client(settings.llm_provider, settings.llm_model, settings.llm_api_key, settings.llm_base_url)
        if settings.llm_fallback_provider:
            fallback = build_client(settings.llm_fallback_provider, settings.llm_fallback_model,
                                    settings.llm_fallback_api_key, settings.llm_fallback_base_url)
            primary = FallbackLLM(primary, fallback)
        _client = primary
    return _client


def set_llm(client: LLMClient | None) -> None:
    """Tests / evaluation scripts can swap the client."""
    global _client
    _client = client

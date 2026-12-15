"""Prove that a real model answers, through the project's own provider layer.

Usage: python manage.py llm-check     (or: python scripts/check_llm.py)

One real call is made through `app.llm.get_llm()`, i.e. the same code path the app uses, so what you see here is what
the parser and the RAG answerer get. It prints which provider and model answered, the round-trip time, and whether the
fallback fired. The answer cache is switched off for this call: a cached answer would hide a dead key or an exhausted
quota, which is exactly what this command exists to catch.

Exit codes: 0 = a real model answered, 1 = every provider failed, 2 = no real provider is configured.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import BaseModel  # noqa: E402

from app.config import settings  # noqa: E402
from app.llm import FallbackLLM, FakeLLM, LLMClient, LLMError, build_preset, get_llm  # noqa: E402


class Ping(BaseModel):
    ok: bool
    arabic_hello: str
    sum: int


SYSTEM = "You are a connectivity test endpoint. Answer with the requested JSON only."
USER = "Return ok=true, arabic_hello = the Arabic word for hello, and sum = 17 + 25."


def _configured_chain() -> list[str]:
    names = [name.strip().lower() for name in settings.llm_providers.split(",") if name.strip()]
    if names:
        return names
    chain = [settings.llm_provider or "fake"]
    if settings.llm_fallback_provider:
        chain.append(settings.llm_fallback_provider)
    return chain


def _answered_by(client: LLMClient) -> tuple[str, str]:
    """(provider, model) that actually produced the answer, plus whether a fallback was needed."""
    if isinstance(client, FallbackLLM):
        index = min(client.fallback_used, len(client.chain) - 1)
        return client.chain[index].name, client.chain[index].model
    return client.name, client.model


def main() -> int:
    configured = _configured_chain()
    if settings.llm_provider == "fake" and not settings.llm_providers:
        print("No real model configured, nothing to check.")
        print("Set LLM_PROVIDERS=groq,gemini with GROQ_API_KEY and GEMINI_API_KEY in .env (see .env.example),")
        print("or a single LLM_PROVIDER with its key. The 'fake' provider is for tests and CI only.")
        return 2

    print(f"Configured chain: {' -> '.join(configured)}")
    print(f"Cache: {'off for this check' if not settings.llm_cache_dir else 'LLM_CACHE_DIR=' + settings.llm_cache_dir + ' (bypassed here)'}")
    try:
        client = get_llm()
    except LLMError as exc:
        print(f"[FAIL] could not build a client: {exc}")
        print("Check the key names and model names in .env against .env.example.")
        return 2

    if isinstance(client, FakeLLM):
        print("[FAIL] no real provider could be built, and the fake provider would only hide that.")
        for name in configured:
            try:
                build_preset(name)
            except LLMError as exc:
                print(f"       {name}: {exc}")
        return 2

    client.cache_enabled = False  # a cached answer would hide a dead key or an exhausted quota
    started = time.time()
    try:
        answer = client.complete_json(SYSTEM, USER, Ping, max_tokens=200)
    except LLMError as exc:
        print(f"[FAIL] no provider answered after {time.time() - started:.1f}s: {exc}")
        if isinstance(client, FallbackLLM):
            print(f"Tried: {' -> '.join(f'{c.name}/{c.model}' for c in client.chain)}")
        return 1
    elapsed = time.time() - started

    provider, model = _answered_by(client)
    fallback_fired = isinstance(client, FallbackLLM) and client.fallback_used > 0
    correct = answer.ok and answer.sum == 42
    print(f"[{'OK' if correct else 'WARN'}] answered by: {provider} ({model})")
    print(f"     round trip: {elapsed:.1f}s")
    print(f"     fallback fired: {'yes - ' + configured[0] + ' did not answer' if fallback_fired else 'no'}")
    print(f"     response: ok={answer.ok} arabic={ascii(answer.arabic_hello)} sum={answer.sum}")
    if not correct:
        print("     The model answered but not with the expected values: check the model name and temperature.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

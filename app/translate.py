"""Translation via Gemini's OpenAI-compatible endpoint (design §8). Errors never contain the key."""

import httpx

SYSTEM_PROMPT = (
    "You are a professional English-to-Chinese translator. Translate the TARGET sentence into "
    "Traditional Chinese as used in Taiwan (繁體中文，台灣用語). Use the CONTEXT sentences only "
    "to understand the meaning; do not translate them. Output only the translation of the "
    "TARGET sentence, with no quotes, notes, or explanations."
)


class LlmError(Exception):
    """Upstream failure (network, timeout, 5xx, malformed or empty reply)."""


class LlmTimeout(LlmError):
    """Upstream request timed out."""


class QuotaExceeded(LlmError):
    """HTTP 429."""


class InvalidApiKey(LlmError):
    """Key rejected by upstream."""


def build_messages(context: list[str], target: str) -> list[dict]:
    ctx = "\n".join(context) if context else "(none)"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"CONTEXT:\n{ctx}\n\nTARGET:\n{target}"},
    ]


def _key_rejected(body: str) -> bool:
    return "API_KEY_INVALID" in body or "api key not valid" in body.lower()


def translate(
    api_key: str,
    model: str,
    messages: list[dict],
    base_url: str,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 30.0,
) -> str:
    if not api_key or any(not 0x21 <= ord(c) <= 0x7E for c in api_key):
        raise InvalidApiKey("invalid api key")  # cannot be sent as an HTTP header value
    url = base_url.rstrip("/") + "/chat/completions"
    try:
        with httpx.Client(transport=transport, timeout=timeout) as client:
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": model, "messages": messages},
            )
    except httpx.TimeoutException as exc:
        raise LlmTimeout(f"upstream request timed out: {type(exc).__name__}") from None
    except httpx.HTTPError as exc:
        raise LlmError(f"upstream request failed: {type(exc).__name__}") from None
    status = resp.status_code
    if status == 429:
        raise QuotaExceeded("quota exceeded")
    if status in (401, 403) or (status == 400 and _key_rejected(resp.text)):
        raise InvalidApiKey("invalid api key")
    if not 200 <= status < 300:
        raise LlmError(f"upstream returned HTTP {status}")
    try:
        content = resp.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise LlmError("malformed upstream response") from None
    if not isinstance(content, str) or not content.strip():
        raise LlmError("empty translation")
    return content.strip()

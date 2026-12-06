"""Translation via Gemini's OpenAI-compatible endpoint (design §8). Errors never contain the key."""

import httpx

DEFAULT_PROMPT = (
    "You are a professional subtitle translator. Translate the TARGET sentence from the "
    "transcript of an English spoken video (such as an interview, talk or lecture) into "
    "Traditional Chinese as used in Taiwan (繁體中文，台灣用語). The text is an automatic "
    'speech-recognition transcript: it contains filler words (for example "like" used as a '
    'filler, "you know", "I mean"), false starts and repetitions, and its punctuation and '
    "sentence boundaries may be "
    "wrong. Translate the meaning into natural, fluent spoken Taiwanese Mandarin, as a skilled "
    "subtitle translator would. Omit filler words and false starts, and avoid stiff "
    "word-by-word translationese. Use the PREVIOUS CONTEXT and FOLLOWING CONTEXT to work out "
    "who or what vague words such as people, they, it or this refer to. Translate metaphors and "
    "idioms with a natural Chinese expression that keeps the speaker's meaning. Use the context "
    "only to understand the meaning; do not translate it. Output only the translation of the "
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


def build_messages(
    system_prompt: str, previous: list[str], target: str, following: list[str]
) -> list[dict]:
    prev = "\n".join(previous) if previous else "(none)"
    foll = "\n".join(following) if following else "(none)"
    user = f"PREVIOUS CONTEXT:\n{prev}\n\nTARGET:\n{target}\n\nFOLLOWING CONTEXT:\n{foll}"
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user},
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

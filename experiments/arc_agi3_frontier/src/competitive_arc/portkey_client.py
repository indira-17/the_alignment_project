import os
import time
from typing import Any

from openai import OpenAI

def make_client() -> OpenAI:
    key = os.environ.get("PORTKEY_API_KEY")
    if not key:
        raise RuntimeError("PORTKEY_API_KEY is missing. Add it to .env.")
    base_url = os.getenv("PORTKEY_BASE_URL", "https://api.portkey.ai/v1")
    return OpenAI(
        api_key=key,
        base_url=base_url,
        default_headers={"x-portkey-api-key": key},
        timeout=90.0,
        max_retries=2,
    )


def extract_final_text(message: Any) -> str:
    """Return the user-facing final answer text only.

    For both Astra and Fable via Portkey chat.completions, the verified final-text
    field is ``message.content``. Do not read or return hidden reasoning fields.
    """
    content = getattr(message, "content", None)
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    # Some SDKs return a list of content parts; concatenate text parts only.
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type") == "text":
                parts.append(str(part.get("text") or ""))
            else:
                text = getattr(part, "text", None)
                if text:
                    parts.append(str(text))
        return "".join(parts)
    return str(content)


def ask_model(model: str, messages: list[dict], max_tokens: int = 300,
              temperature: float = 0) -> dict:
    if not model or not model.startswith("@") or "/" not in model:
        raise ValueError(
            f"Model must be exact Portkey identifier '@provider-slug/model-name'; got {model!r}"
        )
    client = make_client()
    # Newer OpenAI chat models reject max_tokens; they require max_completion_tokens.
    # Anthropic (and most other) providers still expect max_tokens.
    provider = model.split("/", 1)[0].lower()
    model_name = model.split("/", 1)[1].lower()
    uses_completion_tokens = (
        "openai" in provider
        or model_name.startswith("gpt-")
        or model_name.startswith("o1")
        or model_name.startswith("o3")
        or model_name.startswith("o4")
    )
    create_kwargs = {
        "model": model,
        "messages": messages,
    }
    if uses_completion_tokens:
        # gpt-6 / newer OpenAI chat models reject max_tokens.
        create_kwargs["max_completion_tokens"] = max_tokens
    else:
        create_kwargs["max_tokens"] = max_tokens
    # Note: `temperature` is kept in the signature for callers, but neither
    # configured frontier model accepts it (Astra: default-only; Fable: deprecated).
    t0 = time.perf_counter()
    response = client.chat.completions.create(**create_kwargs)
    latency_s = time.perf_counter() - t0
    choice = response.choices[0]
    usage = getattr(response, "usage", None)
    text = extract_final_text(choice.message)
    return {
        "text": text,
        "finish_reason": choice.finish_reason,
        "usage": usage.model_dump() if usage and hasattr(usage, "model_dump") else None,
        "response_id": getattr(response, "id", None),
        "model": getattr(response, "model", model),
        "latency_s": latency_s,
        "empty_final_text": not bool(text and text.strip()),
    }


from typing import Any

from openai import AsyncOpenAI

from config import get_settings


def is_ai_enabled() -> bool:
    settings = get_settings()
    return bool(settings.ai_enabled)


def is_openai_configured() -> bool:
    settings = get_settings()
    return bool(settings.openai_api_key or settings.openai_base_url)


def is_openai_available() -> bool:
    return is_ai_enabled() and is_openai_configured()


def get_openai_unavailability_reason() -> str | None:
    if not is_ai_enabled():
        return "AI usage is disabled by AI_ENABLED=false."
    if not is_openai_configured():
        return "No OpenAI-compatible LLM is configured."
    return None


def get_openai_client() -> AsyncOpenAI | None:
    reason = get_openai_unavailability_reason()
    if reason is not None:
        return None

    settings = get_settings()
    api_key = settings.openai_api_key or "ollama"
    client_kwargs = {"api_key": api_key}
    if settings.openai_base_url:
        client_kwargs["base_url"] = settings.openai_base_url
    return AsyncOpenAI(**client_kwargs)


def _uses_chat_completions_api() -> bool:
    settings = get_settings()
    api_style = str(settings.openai_api_style or "auto").strip().lower()
    if api_style == "chat_completions":
        return True
    if api_style == "responses":
        return False

    base_url = str(settings.openai_base_url or "").strip().lower()
    return "generativelanguage.googleapis.com" in base_url


def _extract_responses_text(response: Any) -> str:
    output_text = str(getattr(response, "output_text", "") or "").strip()
    if output_text:
        return output_text

    output = getattr(response, "output", None)
    fragments: list[str] = []
    if isinstance(output, list):
        for item in output:
            content = getattr(item, "content", None)
            if not isinstance(content, list):
                continue
            for block in content:
                text_value = getattr(block, "text", None)
                if text_value:
                    fragments.append(str(text_value))

    combined = "\n".join(fragment.strip() for fragment in fragments if str(fragment).strip()).strip()
    if combined:
        return combined
    raise ValueError("The configured LLM returned no text output.")


def _extract_chat_completions_text(response: Any) -> str:
    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or not choices:
        raise ValueError("The configured LLM returned no choices.")

    message = getattr(choices[0], "message", None)
    if message is None:
        raise ValueError("The configured LLM returned no message content.")

    content = getattr(message, "content", None)
    if isinstance(content, str) and content.strip():
        return content.strip()

    if isinstance(content, list):
        fragments: list[str] = []
        for block in content:
            text_value = getattr(block, "text", None)
            if text_value:
                fragments.append(str(text_value))
                continue
            if isinstance(block, dict):
                candidate = block.get("text")
                if candidate:
                    fragments.append(str(candidate))
        combined = "\n".join(fragment.strip() for fragment in fragments if str(fragment).strip()).strip()
        if combined:
            return combined

    raise ValueError("The configured LLM returned no text output.")


async def generate_text(messages: list[dict[str, Any]], model: str | None = None) -> str:
    client = get_openai_client()
    if client is None:
        raise ValueError(get_openai_unavailability_reason() or "No OpenAI-compatible LLM is configured.")

    settings = get_settings()
    model_name = model or settings.openai_model

    if _uses_chat_completions_api():
        response = await client.chat.completions.create(
            model=model_name,
            messages=messages,
        )
        return _extract_chat_completions_text(response)

    response = await client.responses.create(
        model=model_name,
        input=messages,
    )
    return _extract_responses_text(response)

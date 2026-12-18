import anthropic
import openai

from app.config import settings

_FAST_CLAUDE_MODEL = "claude-haiku-4-5"

_anthropic_client: anthropic.AsyncAnthropic | None = None
_openai_client: openai.AsyncOpenAI | None = None


class AIError(Exception):
    """The AI provider failed or declined; message is safe to show the user."""


def use_openai() -> bool:
    return settings.ai_provider == "openai"


def ai_configured() -> bool:
    if use_openai():
        return bool(settings.openai_api_key)
    return bool(settings.anthropic_aws_workspace_id or settings.anthropic_api_key)


def _get_anthropic() -> anthropic.AsyncAnthropic:
    """Claude Platform on AWS if ANTHROPIC_AWS_WORKSPACE_ID is set, else the direct API key.

    On AWS, credentials come from the standard AWS chain
    (AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY, ~/.aws profile, or instance role).
    """
    global _anthropic_client
    if _anthropic_client is None:
        if settings.anthropic_aws_workspace_id:
            _anthropic_client = anthropic.AsyncAnthropicAWS(
                aws_region=settings.aws_region,
                workspace_id=settings.anthropic_aws_workspace_id,
            )
        else:
            _anthropic_client = anthropic.AsyncAnthropic(
                api_key=settings.anthropic_api_key
            )
    return _anthropic_client


def _get_openai() -> openai.AsyncOpenAI:
    global _openai_client
    if _openai_client is None:
        _openai_client = openai.AsyncOpenAI(api_key=settings.openai_api_key)
    return _openai_client


async def _complete_claude(
    messages: list[dict], system: str | None, fast: bool, max_tokens: int
) -> str:
    kwargs: dict = {"messages": messages, "max_tokens": max_tokens}
    if system:
        kwargs["system"] = system
    if fast:
        kwargs["model"] = _FAST_CLAUDE_MODEL
    else:
        # Sonnet 5.5 always thinks; max_tokens covers thinking + answer.
        kwargs["model"] = settings.ai_model
        kwargs["output_config"] = {"effort": "low"}

    response = await _get_anthropic().messages.create(**kwargs)
    if response.stop_reason == "refusal":
        raise AIError("Claude declined this request")
    # content may start with a thinking block, so take the text block
    return next((b.text for b in response.content if b.type == "text"), "")


async def _complete_openai(messages: list[dict], system: str | None) -> str:
    if system:
        messages = [{"role": "system", "content": system}, *messages]
    # ponytail: one model for all calls; reasoning tokens count toward the cap,
    # so a small max_tokens meant for Haiku would leave reasoning models with no answer.
    response = await _get_openai().chat.completions.create(
        model=settings.openai_model,
        messages=messages,  # type: ignore[arg-type]
        max_completion_tokens=16000,
    )
    message = response.choices[0].message
    if message.refusal:
        raise AIError("OpenAI declined this request")
    return message.content or ""


async def complete(
    messages: list[dict],
    system: str | None = None,
    *,
    fast: bool = False,
    max_tokens: int = 16000,
) -> str:
    """Send a chat to the provider set by AI_PROVIDER (claude or openai); return the reply text.

    fast picks Claude Haiku for short classification calls (OpenAI uses OPENAI_MODEL for all).
    Raises AIError on any provider failure or refusal, or if the provider has no credentials.
    """
    if not ai_configured():
        raise AIError(f"AI provider '{settings.ai_provider}' is not configured")
    try:
        if use_openai():
            return await _complete_openai(messages, system)
        return await _complete_claude(messages, system, fast, max_tokens)
    # RuntimeError: AWS credentials not found
    except (anthropic.APIError, openai.APIError, RuntimeError) as e:
        raise AIError(str(e)) from e

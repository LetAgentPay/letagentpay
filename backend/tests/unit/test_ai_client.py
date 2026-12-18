"""Tests for AI provider selection (AI_PROVIDER) and complete(): Claude API key, Claude on AWS, OpenAI."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import anthropic
import openai
import pytest

from app.services import ai_client
from app.services.ai_client import AIError, complete


@pytest.fixture(autouse=True)
def _reset_clients():
    ai_client._anthropic_client = None
    ai_client._openai_client = None
    with (
        patch.object(ai_client.settings, "ai_provider", "claude"),
        patch.object(ai_client.settings, "anthropic_api_key", "sk-ant-test"),
        patch.object(ai_client.settings, "openai_api_key", "sk-test"),
    ):
        yield
    ai_client._anthropic_client = None
    ai_client._openai_client = None


def _claude(content, stop_reason="end_turn"):
    client = MagicMock()
    client.messages.create = AsyncMock(
        return_value=SimpleNamespace(content=content, stop_reason=stop_reason)
    )
    return patch.object(ai_client, "_get_anthropic", return_value=client), client


def _openai(content, refusal=None):
    message = SimpleNamespace(content=content, refusal=refusal)
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(choices=[SimpleNamespace(message=message)])
    )
    return patch.object(ai_client, "_get_openai", return_value=client), client


class TestGetAnthropic:
    def test_direct_key_by_default(self):
        with (
            patch.object(ai_client.settings, "anthropic_api_key", "sk-ant-test"),
            patch.object(ai_client.settings, "anthropic_aws_workspace_id", ""),
        ):
            client = ai_client._get_anthropic()
        assert type(client) is anthropic.AsyncAnthropic

    def test_aws_when_workspace_id_set(self, monkeypatch):
        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIATEST")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
        with (
            patch.object(ai_client.settings, "anthropic_api_key", ""),
            patch.object(ai_client.settings, "anthropic_aws_workspace_id", "wrkspc_1"),
            patch.object(ai_client.settings, "aws_region", "us-east-1"),
        ):
            client = ai_client._get_anthropic()
        assert isinstance(client, anthropic.AsyncAnthropicAWS)
        assert client.aws_region == "us-east-1"
        assert client.workspace_id == "wrkspc_1"

    def test_client_is_cached(self):
        with patch.object(ai_client.settings, "anthropic_aws_workspace_id", ""):
            assert ai_client._get_anthropic() is ai_client._get_anthropic()


class TestAiConfigured:
    @pytest.mark.parametrize(
        "provider,openai_key,key,workspace,expected",
        [
            ("claude", "", "", "", False),
            ("claude", "", "sk-ant-x", "", True),
            ("claude", "", "", "wrkspc_1", True),
            ("claude", "sk-x", "", "", False),
            ("openai", "sk-x", "", "", True),
            ("openai", "", "sk-ant-x", "", False),
        ],
    )
    def test_configured(self, provider, openai_key, key, workspace, expected):
        with (
            patch.object(ai_client.settings, "ai_provider", provider),
            patch.object(ai_client.settings, "openai_api_key", openai_key),
            patch.object(ai_client.settings, "anthropic_api_key", key),
            patch.object(ai_client.settings, "anthropic_aws_workspace_id", workspace),
        ):
            assert ai_client.ai_configured() is expected


class TestCompleteNotConfigured:
    async def test_raises_without_calling_provider(self):
        p, client = _claude([])
        with (
            p,
            patch.object(ai_client.settings, "anthropic_api_key", ""),
            patch.object(ai_client.settings, "anthropic_aws_workspace_id", ""),
            pytest.raises(AIError, match="not configured"),
        ):
            await complete([{"role": "user", "content": "q"}])
        client.messages.create.assert_not_called()


class TestCompleteClaude:
    async def test_skips_thinking_block(self):
        p, client = _claude(
            [
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text="answer"),
            ]
        )
        with p:
            assert await complete([{"role": "user", "content": "q"}], "sys") == "answer"
        kwargs = client.messages.create.call_args.kwargs
        assert kwargs["model"] == ai_client.settings.ai_model
        assert kwargs["system"] == "sys"

    async def test_fast_uses_haiku_without_system(self):
        p, client = _claude([SimpleNamespace(type="text", text="other")])
        with p:
            await complete([{"role": "user", "content": "q"}], fast=True, max_tokens=20)
        kwargs = client.messages.create.call_args.kwargs
        assert kwargs["model"] == ai_client._FAST_CLAUDE_MODEL
        assert kwargs["max_tokens"] == 20
        assert "system" not in kwargs

    async def test_refusal_raises(self):
        p, _ = _claude([], stop_reason="refusal")
        with p, pytest.raises(AIError, match="declined"):
            await complete([{"role": "user", "content": "q"}])

    async def test_api_error_becomes_ai_error(self):
        client = MagicMock()
        client.messages.create = AsyncMock(
            side_effect=anthropic.APIConnectionError(request=MagicMock())
        )
        with (
            patch.object(ai_client, "_get_anthropic", return_value=client),
            pytest.raises(AIError),
        ):
            await complete([{"role": "user", "content": "q"}])


class TestCompleteOpenAI:
    async def test_used_when_provider_is_openai(self):
        p, client = _openai("answer")
        with p, patch.object(ai_client.settings, "ai_provider", "openai"):
            reply = await complete([{"role": "user", "content": "q"}], "sys", fast=True)
        assert reply == "answer"
        kwargs = client.chat.completions.create.call_args.kwargs
        assert kwargs["model"] == ai_client.settings.openai_model
        assert kwargs["messages"] == [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "q"},
        ]

    async def test_refusal_raises(self):
        p, _ = _openai(None, refusal="no")
        with (
            p,
            patch.object(ai_client.settings, "ai_provider", "openai"),
            pytest.raises(AIError, match="declined"),
        ):
            await complete([{"role": "user", "content": "q"}])

    async def test_api_error_becomes_ai_error(self):
        client = MagicMock()
        client.chat.completions.create = AsyncMock(
            side_effect=openai.APIConnectionError(request=MagicMock())
        )
        with (
            patch.object(ai_client, "_get_openai", return_value=client),
            patch.object(ai_client.settings, "ai_provider", "openai"),
            pytest.raises(AIError),
        ):
            await complete([{"role": "user", "content": "q"}])

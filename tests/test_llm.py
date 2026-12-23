import json
from types import SimpleNamespace

import pytest

from config.settings import settings
from db.models import Platform
from affiliate.llm.adapter import LLMResponse, get_provider, parse_json_object
from affiliate.llm.anthropic_provider import AnthropicProvider
from affiliate.llm.openrouter_provider import OpenRouterProvider
from affiliate.planner.generate import generate_edit_plan
from affiliate.planner.prompt import SYSTEM_PROMPT
from affiliate.planner.schema import InvalidPlan


VALID = {
    "platforms": {
        "youtube": {
            "trim": [0, 30],
            "title": "Gamis",
            "description": "Gamis nyaman",
            "hashtags": ["#gamis", "#busana", "#hijab"],
        }
    },
    "subtitles": {"style": "brand-default", "highlight": []},
    "overlays": [
        {"type": "hook", "text": "Gamis nyaman", "start": 0, "end": 2},
        {"type": "lower_third", "start": 3, "end": 7},
        {"type": "cta", "start": -3},
    ],
    "audio": {"bgm_mood": "ceria", "duck_under_speech": True},
    "look": {"lut": "neutral", "intensity": 0.3},
    "ai_disclosure": {"synthetic_voice": False, "generated_visuals": False},
}


class FakeProvider:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        answer = next(self.answers)
        if isinstance(answer, Exception):
            raise answer
        return LLMResponse(answer, "fake", "fake-model", 1, 2, 0.0)


def generate(provider):
    return generate_edit_plan(
        transcript="halo",
        duration_s=60,
        product_name="Gamis",
        platforms=[Platform.youtube],
        reviewer_note="ubah hook",
        provider=provider,
    )


@pytest.mark.parametrize(
    "text", ['{"a": 1}', '```json\n{"a": 1}\n```', 'Here: {"a": 1} done']
)
def test_parse_json_object(text):
    assert parse_json_object(text) == {"a": 1}


@pytest.mark.parametrize("text", ["garbage", "{bad}", "[]"])
def test_parse_json_rejects_invalid(text):
    with pytest.raises(ValueError):
        parse_json_object(text)


def test_valid_first_answer():
    provider = FakeProvider(json.dumps(VALID))
    plan, responses = generate(provider)
    assert plan.platforms.youtube.title == "Gamis"
    assert len(provider.calls) == len(responses) == 1
    assert provider.calls[0][0] == SYSTEM_PROMPT
    assert "ubah hook" in provider.calls[0][1]


@pytest.mark.parametrize(
    "bad,error", [("garbage", "No JSON object found"), ("{}", "schema:")]
)
def test_repair_once(bad, error):
    provider = FakeProvider(bad, json.dumps(VALID))
    plan, responses = generate(provider)
    assert plan.platforms.youtube.title == "Gamis"
    assert len(provider.calls) == len(responses) == 2
    assert provider.calls[1][0] == SYSTEM_PROMPT
    assert bad in provider.calls[1][1] and error in provider.calls[1][1]


def test_two_invalid_answers_raise_invalid_plan():
    provider = FakeProvider("garbage", "{}")
    with pytest.raises(InvalidPlan):
        generate(provider)
    assert len(provider.calls) == 2


def test_provider_error_propagates_without_repair():
    provider = FakeProvider(ValueError("API failure"))
    with pytest.raises(ValueError, match="API failure"):
        generate(provider)
    assert len(provider.calls) == 1


def test_unknown_provider(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "unknown")
    with pytest.raises(ValueError, match="unknown"):
        get_provider()


def test_anthropic_fake_client_and_cost(monkeypatch):
    monkeypatch.setattr(settings, "llm_input_usd_per_mtok", 2.0)
    monkeypatch.setattr(settings, "llm_output_usd_per_mtok", 5.0)
    monkeypatch.setattr(settings, "claude_model", "test-model")
    monkeypatch.setattr(settings, "llm_max_tokens", 123)
    calls = []
    response = SimpleNamespace(
        model="returned-model",
        content=[SimpleNamespace(type="text", text="answer")],
        usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
    )
    client = SimpleNamespace(
        messages=SimpleNamespace(create=lambda **kw: calls.append(kw) or response)
    )
    result = AnthropicProvider(client).complete("system", "user")
    assert result == LLMResponse(
        "answer", "anthropic", "returned-model", 1000, 200, 0.003
    )
    assert calls == [
        {
            "model": "test-model",
            "max_tokens": 123,
            "system": "system",
            "messages": [{"role": "user", "content": "user"}],
        }
    ]


def test_openrouter_fake_client_and_cost(monkeypatch):
    monkeypatch.setattr(settings, "llm_input_usd_per_mtok", 2.0)
    monkeypatch.setattr(settings, "llm_output_usd_per_mtok", 5.0)
    monkeypatch.setattr(settings, "openrouter_api_key", "dummy")
    monkeypatch.setattr(settings, "openrouter_model", "test-model")
    monkeypatch.setattr(settings, "llm_max_tokens", 123)
    calls = []
    payload = {
        "model": "returned-model",
        "choices": [{"message": {"content": "answer"}}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 200},
    }
    response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)
    client = SimpleNamespace(post=lambda url, **kw: calls.append((url, kw)) or response)
    result = OpenRouterProvider(client).complete("system", "user")
    assert result == LLMResponse(
        "answer", "openrouter", "returned-model", 1000, 200, 0.003
    )
    assert calls == [
        (
            "https://openrouter.ai/api/v1/chat/completions",
            {
                "headers": {"Authorization": "Bearer dummy"},
                "json": {
                    "model": "test-model",
                    "max_tokens": 123,
                    "messages": [
                        {"role": "system", "content": "system"},
                        {"role": "user", "content": "user"},
                    ],
                },
            },
        )
    ]


def test_get_provider_openrouter(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "openrouter")
    assert isinstance(get_provider(), OpenRouterProvider)


def test_client_is_lazy_and_sdk_retries_are_disabled(monkeypatch):
    calls = []
    client = SimpleNamespace(
        messages=SimpleNamespace(
            create=lambda **kw: SimpleNamespace(
                model="model",
                content=[],
                usage=SimpleNamespace(input_tokens=0, output_tokens=0),
            )
        )
    )
    monkeypatch.setattr(
        "affiliate.llm.anthropic_provider.anthropic.Anthropic",
        lambda **kw: calls.append(kw) or client,
    )
    monkeypatch.setattr(settings, "anthropic_api_key", "dummy")
    provider = AnthropicProvider()
    assert not calls
    provider.complete("system", "user")
    assert calls == [{"api_key": "dummy", "max_retries": 0}]


def test_images_are_sent_before_the_text(monkeypatch):
    from affiliate.llm import anthropic_provider, openrouter_provider

    assert openrouter_provider._content("hi", None) == "hi"
    assert openrouter_provider._content("hi", [b"\xff\xd8"]) == [
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,/9g="}},
        {"type": "text", "text": "hi"},
    ]
    assert anthropic_provider._content("hi", [b"\xff\xd8"]) == [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "/9g="}},
        {"type": "text", "text": "hi"},
    ]

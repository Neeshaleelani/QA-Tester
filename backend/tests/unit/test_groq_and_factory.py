"""Groq adapter and provider selection, with a fake client (no network, no key)."""

from types import SimpleNamespace

import groq
import httpx
import pytest
from pydantic import BaseModel, ValidationError

from qa_agent.config.settings import Settings
from qa_agent.llm.base import LLMError
from qa_agent.llm.claude import ClaudeLLM
from qa_agent.llm.factory import build_llm
from qa_agent.llm.groq import GroqLLM
from qa_agent.llm.unconfigured import UnconfiguredLLM


class Answer(BaseModel):
    verdict: str


def _reply(content, finish="stop", usage=(12, 4)):
    return SimpleNamespace(
        choices=[SimpleNamespace(finish_reason=finish, message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=usage[0], completion_tokens=usage[1]),
    )


class FakeGroq:
    def __init__(self, reply=None, error=None):
        self.calls: list[dict] = []
        self._reply, self._error = reply, error
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        return self._reply


def _llm(reply=None, error=None):
    client = FakeGroq(reply, error)
    return GroqLLM(client=client, strong_model="big", fast_model="small"), client


def run(llm, agent="planner"):
    return llm.structured(agent=agent, system="sys", user="usr", schema=Answer)


def test_parses_json_counts_tokens_and_asks_for_json_mode():
    llm, client = _llm(_reply('{"verdict": "ok"}'))
    result = run(llm)
    assert result.parsed.verdict == "ok"
    assert (result.tokens_in, result.tokens_out) == (12, 4)
    call = client.calls[0]
    assert call["response_format"] == {"type": "json_object"}
    assert call["model"] == "big"
    assert "JSON Schema" in call["messages"][0]["content"]  # schema is in the prompt
    assert "verdict" in call["messages"][0]["content"]


def test_markdown_fences_are_stripped():
    llm, _ = _llm(_reply('```json\n{"verdict": "fenced"}\n```'))
    assert run(llm).parsed.verdict == "fenced"


@pytest.mark.parametrize("content", ["no json here", '{"wrong": 1}', None])
def test_bad_structure_raises_validation_error(content):
    llm, _ = _llm(_reply(content))
    with pytest.raises(ValidationError):
        run(llm)


def test_groq_json_validate_failed_is_retryable_but_other_400s_are_not():
    request = httpx.Request("POST", "https://api.groq.com/x")

    def bad_request(message):
        response = httpx.Response(400, request=request)
        return groq.BadRequestError(message, response=response, body=None)

    llm, _ = _llm(error=bad_request("json_validate_failed: could not parse"))
    with pytest.raises(ValidationError):
        run(llm)

    llm, _ = _llm(error=bad_request("model_not_found"))
    with pytest.raises(groq.BadRequestError):
        run(llm)


def test_cut_off_answer_is_an_llm_error():
    llm, _ = _llm(_reply('{"verdict": "par', finish="length"))
    with pytest.raises(LLMError):
        run(llm)


def test_model_choice_by_agent():
    llm, _ = _llm()
    assert llm.model_for("analyst") == "big"
    assert llm.model_for("api") == "small"


def _settings(tmp_path, **kw):
    return Settings(data_dir=tmp_path, _env_file=None, **kw)


def test_factory_auto_prefers_groq_then_anthropic_then_none(tmp_path):
    assert isinstance(build_llm(_settings(tmp_path)), UnconfiguredLLM)
    assert isinstance(build_llm(_settings(tmp_path, anthropic_api_key="a")), ClaudeLLM)
    both = _settings(tmp_path, anthropic_api_key="a", groq_api_key="g")
    assert isinstance(build_llm(both), GroqLLM)


def test_factory_explicit_provider_and_missing_key(tmp_path):
    keys = {"anthropic_api_key": "a", "groq_api_key": "g"}
    assert isinstance(build_llm(_settings(tmp_path, llm_provider="anthropic", **keys)), ClaudeLLM)
    assert isinstance(build_llm(_settings(tmp_path, llm_provider="none", **keys)), UnconfiguredLLM)
    with pytest.raises(ValueError, match="QA_GROQ_API_KEY"):
        build_llm(_settings(tmp_path, llm_provider="groq"))


def test_keys_never_appear_in_settings_repr(tmp_path):
    shown = repr(_settings(tmp_path, groq_api_key="gsk_secret", anthropic_api_key="sk-secret"))
    assert "gsk_secret" not in shown and "sk-secret" not in shown

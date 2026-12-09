"""The Claude adapter, tested with a fake SDK client (no network, no key, no cost)."""

from types import SimpleNamespace

import pytest
from pydantic import BaseModel, ValidationError

from qa_agent.llm.claude import ClaudeError, ClaudeLLM


class Answer(BaseModel):
    verdict: str


def _response(*, parsed=None, text="", stop="end_turn", usage=(10, 5, 0, 0)):
    return SimpleNamespace(
        stop_reason=stop,
        parsed_output=parsed,
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(
            input_tokens=usage[0],
            output_tokens=usage[1],
            cache_creation_input_tokens=usage[2],
            cache_read_input_tokens=usage[3],
        ),
    )


class FakeClient:
    def __init__(self, response):
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(parse=self._parse)
        self._response = response

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


def _llm(response) -> tuple[ClaudeLLM, FakeClient]:
    client = FakeClient(response)
    return ClaudeLLM(client=client), client


def test_returns_parsed_answer_and_counts_all_input_tokens():
    llm, client = _llm(_response(parsed=Answer(verdict="ok"), usage=(10, 5, 3, 7)))
    result = llm.structured(agent="planner", system="s", user="u", schema=Answer)
    assert result.parsed.verdict == "ok"
    assert (result.tokens_in, result.tokens_out, result.tokens) == (20, 5, 25)
    call = client.calls[0]
    assert call["output_format"] is Answer
    assert call["system"] == "s"
    assert call["messages"] == [{"role": "user", "content": "u"}]


def test_reasoning_agents_use_strong_model_and_testers_the_fast_one():
    llm = ClaudeLLM(client=FakeClient(None), strong_model="big", fast_model="small")
    for agent in ("planner", "analyst", "writer", "reviewer"):
        assert llm.model_for(agent) == "big"
    assert llm.model_for("api") == "small"
    assert llm.model_for("something-new") == "small"


def test_no_sampling_or_thinking_parameters_are_sent():
    llm, client = _llm(_response(parsed=Answer(verdict="ok")))
    llm.structured(agent="api", system="s", user="u", schema=Answer)
    sent = client.calls[0]
    assert not {"temperature", "top_p", "top_k", "thinking"} & sent.keys()


def test_unparsed_text_is_validated_and_invalid_text_raises_validation_error():
    good, _ = _llm(_response(text='{"verdict": "fine"}'))
    assert (
        good.structured(agent="api", system="s", user="u", schema=Answer).parsed.verdict == "fine"
    )

    bad, _ = _llm(_response(text="not json at all"))
    with pytest.raises(ValidationError):  # the exact error call_llm retries on
        bad.structured(agent="api", system="s", user="u", schema=Answer)


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_refusal_and_cutoff_are_not_retried_as_bad_structure(stop):
    llm, _ = _llm(_response(stop=stop))
    with pytest.raises(ClaudeError):
        llm.structured(agent="writer", system="s", user="u", schema=Answer)

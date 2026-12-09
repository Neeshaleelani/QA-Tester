"""Claude adapter: the real model behind the ``LLM`` Protocol.

Design notes
* Structured output: the SDK's ``messages.parse`` sends the pydantic schema and validates the
  reply. If the model's text still does not fit, ``ValidationError`` is raised and the graph's
  ``call_llm`` retries (the contract in ``llm/base.py``).
* Reasoning agents (planner, analyst, writer, reviewer) use the strong model; the testers use
  the faster, cheaper one (TRD). Unknown agent names fall back to the strong model.
* We send no ``temperature``/``thinking``/``effort``: current models reject sampling params
  and think adaptively on their own.
* The SDK already retries 429/5xx/timeouts (``max_retries``), so there is no retry loop here.
"""

from typing import Any

import anthropic
from pydantic import BaseModel

from qa_agent.llm.base import LLMError, LLMResult

STRONG_AGENTS = frozenset({"planner", "analyst", "writer", "reviewer"})
MAX_OUTPUT_TOKENS = 16_000  # non-streaming ceiling that stays under SDK HTTP timeouts


class ClaudeError(LLMError):
    """The model answered, but not with a usable result (refusal or cut-off)."""


class ClaudeLLM:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        strong_model: str = "claude-opus-5-5",
        fast_model: str = "claude-sonnet-5-5",
        timeout_s: float = 120.0,
        max_retries: int = 2,
        client: Any | None = None,
    ) -> None:
        # ``client`` lets tests inject a fake. api_key=None means "use the SDK's own
        # credential lookup" (ANTHROPIC_API_KEY or ``ant auth login``).
        self._client = client or anthropic.Anthropic(
            api_key=api_key, timeout=timeout_s, max_retries=max_retries
        )
        self._strong = strong_model
        self._fast = fast_model

    def model_for(self, agent: str) -> str:
        return self._strong if agent in STRONG_AGENTS else self._fast

    def structured[T: BaseModel](
        self, *, agent: str, system: str, user: str, schema: type[T]
    ) -> LLMResult[T]:
        response = self._client.messages.parse(
            model=self.model_for(agent),
            max_tokens=MAX_OUTPUT_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
        )
        if response.stop_reason == "refusal":
            raise ClaudeError(f"{agent}: the model declined this request")
        if response.stop_reason == "max_tokens":
            raise ClaudeError(f"{agent}: the answer was cut off at {MAX_OUTPUT_TOKENS} tokens")

        parsed = response.parsed_output
        if parsed is None:
            # Not parsed by the SDK: validate the raw text ourselves. This raises
            # pydantic.ValidationError, which is exactly what the caller retries on.
            text = "".join(b.text for b in response.content if b.type == "text")
            parsed = schema.model_validate_json(text)

        u = response.usage
        tokens_in = (
            u.input_tokens
            + (getattr(u, "cache_creation_input_tokens", 0) or 0)
            + (getattr(u, "cache_read_input_tokens", 0) or 0)
        )
        return LLMResult(parsed=parsed, tokens_in=tokens_in, tokens_out=u.output_tokens)

"""Groq adapter (free tier friendly): open models behind the same ``LLM`` Protocol.

Open models follow strict schemas less reliably than Claude, so this adapter is defensive:
* JSON mode is requested, and the pydantic schema is written into the prompt;
* markdown fences are stripped, then the text is validated by pydantic;
* anything that does not fit raises ``ValidationError`` and ``call_llm`` retries it.
Rate limits (HTTP 429) are retried by the SDK with the server's retry-after delay.
"""

import json
import re
from typing import Any

import groq
from pydantic import BaseModel

from qa_agent.llm.base import LLMError, LLMResult

STRONG_AGENTS = frozenset({"planner", "analyst", "writer", "reviewer"})
MAX_OUTPUT_TOKENS = 4_096  # modest on purpose: free-tier limits count tokens per minute

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


class GroqLLM:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        strong_model: str = "openai/gpt-oss-120b",
        fast_model: str = "openai/gpt-oss-20b",
        timeout_s: float = 60.0,
        max_retries: int = 4,
        client: Any | None = None,
    ) -> None:
        self._client = client or groq.Groq(
            api_key=api_key, timeout=timeout_s, max_retries=max_retries
        )
        self._strong = strong_model
        self._fast = fast_model

    def model_for(self, agent: str) -> str:
        return self._strong if agent in STRONG_AGENTS else self._fast

    def structured[T: BaseModel](
        self, *, agent: str, system: str, user: str, schema: type[T]
    ) -> LLMResult[T]:
        instructions = (
            f"{system}\n\nReply with ONE JSON object and nothing else (no markdown). "
            f"It must match this JSON Schema:\n{json.dumps(schema.model_json_schema())}"
        )
        try:
            response = self._client.chat.completions.create(
                model=self.model_for(agent),
                max_tokens=MAX_OUTPUT_TOKENS,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": user},
                ],
            )
        except groq.BadRequestError as exc:
            # Groq rejects replies it could not produce as valid JSON. Treat that as a bad
            # structure (retryable); every other 400 is a real bug and propagates.
            if "json_validate_failed" in str(exc):
                schema.model_validate_json("")  # raises pydantic.ValidationError
            raise

        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise LLMError(f"{agent}: the answer was cut off at {MAX_OUTPUT_TOKENS} tokens")

        text = _FENCE.sub("", choice.message.content or "")
        parsed = schema.model_validate_json(text)  # ValidationError -> caller retries
        usage = response.usage
        return LLMResult(
            parsed=parsed,
            tokens_in=usage.prompt_tokens or 0,
            tokens_out=usage.completion_tokens or 0,
        )

"""A scripted LLM for tests and offline development."""

import threading
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from qa_agent.llm.base import LLMResult

Handler = Callable[[str], Any]  # receives the user prompt, returns a model or a dict


class FakeLLM:
    """Returns whatever the handler registered for the requested schema returns.

    A handler may return a dict, which is validated just like a real model answer,
    so tests can simulate a malformed response by returning an invalid dict.
    """

    def __init__(
        self, handlers: dict[type[BaseModel], Handler], tokens: tuple[int, int] = (100, 50)
    ) -> None:
        self.handlers = handlers
        self._tokens = tokens
        self.calls: list[tuple[str, str]] = []  # (agent, user prompt)
        self._lock = threading.Lock()

    def structured[T: BaseModel](
        self, *, agent: str, system: str, user: str, schema: type[T]
    ) -> LLMResult[T]:
        with self._lock:
            self.calls.append((agent, user))
        parsed = schema.model_validate(self.handlers[schema](user))
        return LLMResult(parsed=parsed, tokens_in=self._tokens[0], tokens_out=self._tokens[1])

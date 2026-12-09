"""Placeholder used while no model is configured."""

from pydantic import BaseModel

from qa_agent.llm.base import LLMResult


class LLMNotConfigured(RuntimeError):
    """Raised when a run needs a model but none is configured."""


class UnconfiguredLLM:
    def structured[T: BaseModel](
        self, *, agent: str, system: str, user: str, schema: type[T]
    ) -> LLMResult[T]:
        raise LLMNotConfigured("No LLM is configured. Set one up before starting runs.")

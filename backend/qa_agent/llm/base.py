"""The one interface every agent uses to talk to a language model.

Nodes depend on this Protocol, never on a vendor SDK. That gives us:
* free, deterministic tests (``FakeLLM``),
* one place to add the Claude adapter, retries and token accounting,
* the freedom to give reasoning agents a stronger model than the testers.
"""

from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


class LLMError(RuntimeError):
    """The model answered, but not with a usable result (refusal or cut-off). Not retried."""


@dataclass(frozen=True)
class LLMResult[T: BaseModel]:
    parsed: T
    tokens_in: int
    tokens_out: int

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out


class LLM(Protocol):
    def structured[T: BaseModel](
        self, *, agent: str, system: str, user: str, schema: type[T]
    ) -> LLMResult[T]:
        """Return an answer validated against ``schema``.

        Implementations must raise ``pydantic.ValidationError`` when the model's
        answer does not match the schema; the caller decides whether to retry.
        """
        ...

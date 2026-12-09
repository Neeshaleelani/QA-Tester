"""Hard per-run budgets (tokens and tool calls). Thread-safe, because the four
testers run in parallel and share one budget."""

import threading
from dataclasses import dataclass, field

from qa_agent.tools.safety.errors import BudgetExceeded


@dataclass
class RunBudget:
    token_budget: int
    tool_call_budget: int
    tokens_used: int = 0
    tool_calls_used: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def ensure_room(self) -> None:
        """Raise ``BudgetExceeded`` if either budget is used up."""
        with self._lock:
            self._raise_if_exhausted()

    def reserve_tool_call(self) -> None:
        """Check and count one tool call atomically, so parallel testers cannot
        both take the last slot."""
        with self._lock:
            self._raise_if_exhausted()
            self.tool_calls_used += 1

    def record_tokens(self, count: int) -> None:
        with self._lock:
            self.tokens_used += count

    @property
    def exhausted(self) -> bool:
        with self._lock:
            return (
                self.tokens_used >= self.token_budget
                or self.tool_calls_used >= self.tool_call_budget
            )

    def _raise_if_exhausted(self) -> None:
        if self.tokens_used >= self.token_budget:
            raise BudgetExceeded(f"token budget reached ({self.token_budget})")
        if self.tool_calls_used >= self.tool_call_budget:
            raise BudgetExceeded(f"tool-call budget reached ({self.tool_call_budget})")

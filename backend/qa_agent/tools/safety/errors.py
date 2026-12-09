"""Exceptions raised by the safety layer.

Two families, handled differently by the graph:

* ``SafetyViolation``: the call was *refused*. Never retried. The affected test is
  recorded as a gap ("blocked by safety rules").
* ``ToolFailed``: the call was allowed but the tool broke after retries. Recorded as
  an error and a gap, and the run continues.
"""


class SafetyViolation(Exception):
    """A call was refused by a safety rule."""

    code = "safety_violation"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class RunNotActive(SafetyViolation):
    code = "run_not_active"


class BudgetExceeded(SafetyViolation):
    code = "budget_exceeded"


class HostNotAllowed(SafetyViolation):
    code = "host_not_allowed"


class ActionBlocked(SafetyViolation):
    code = "action_blocked"


class SecretUnavailable(SafetyViolation):
    """The vault has no secret for the referenced name. The test becomes a gap."""

    code = "secret_unavailable"


class TransientToolError(Exception):
    """Raised *by a tool* for network errors or timeouts. The wrapper retries these."""


class ToolFailed(Exception):
    """The tool still failed after all retries."""

    def __init__(self, message: str, attempts: int = 1) -> None:
        super().__init__(message)
        self.attempts = attempts

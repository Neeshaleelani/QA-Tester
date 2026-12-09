"""Public surface of the safety layer. Import from here, not from submodules."""

from qa_agent.tools.safety.budget import RunBudget
from qa_agent.tools.safety.errors import (
    ActionBlocked,
    BudgetExceeded,
    HostNotAllowed,
    RunNotActive,
    SafetyViolation,
    SecretUnavailable,
    ToolFailed,
    TransientToolError,
)
from qa_agent.tools.safety.ratelimit import RateLimiter
from qa_agent.tools.safety.redaction import redact_text, redact_value
from qa_agent.tools.safety.wrapper import (
    AgentEvent,
    EvidenceRef,
    RunContext,
    SafetyWrapper,
    ToolOutcome,
    ToolRaw,
    ToolRequest,
    sha256_hex,
)

__all__ = [
    "ActionBlocked",
    "AgentEvent",
    "BudgetExceeded",
    "EvidenceRef",
    "HostNotAllowed",
    "RateLimiter",
    "RunBudget",
    "RunContext",
    "RunNotActive",
    "SafetyViolation",
    "SafetyWrapper",
    "SecretUnavailable",
    "ToolFailed",
    "ToolOutcome",
    "ToolRaw",
    "ToolRequest",
    "TransientToolError",
    "redact_text",
    "redact_value",
    "sha256_hex",
]

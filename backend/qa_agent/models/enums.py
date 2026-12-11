"""Fixed vocabularies, mirroring the PostgreSQL enums in the Backend Schema doc.

Using Enum (not free strings) means a typo like "Critcal" is rejected immediately.
StrEnum makes values behave like plain strings in JSON.
"""

from enum import StrEnum


class Environment(StrEnum):
    DEV = "dev"
    STAGING = "staging"
    TEST = "test"  # note: there is deliberately no "production"


class TestType(StrEnum):
    __test__ = False  # stop pytest mistaking this class for a test class
    FUNCTIONAL = "functional"
    API = "api"
    SECURITY = "security"
    PERFORMANCE = "performance"
    CODE = "code"  # static scan of the site's source repository; never runs the code


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Confidence(StrEnum):
    VERIFIED = "verified"
    SUSPECTED = "suspected"


class TestStatus(StrEnum):
    __test__ = False
    PLANNED = "planned"
    PASSED = "passed"
    FAILED = "failed"
    FLAKY = "flaky"
    SKIPPED = "skipped"
    NOT_TESTED = "not_tested"


class Verdict(StrEnum):
    READY = "ready"
    READY_WITH_CONDITIONS = "ready_with_conditions"
    NOT_READY = "not_ready"


class EvidenceKind(StrEnum):
    REQUEST = "request"
    RESPONSE = "response"
    LOG = "log"
    SCREENSHOT = "screenshot"
    METRIC = "metric"
    CODE_EXCERPT = "code_excerpt"


class RunStatus(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    RUNNING = "running"
    ANALYSING = "analysing"
    WRITING = "writing"
    REVIEWING = "reviewing"
    COMPLETE = "complete"
    FAILED = "failed"
    STOPPED = "stopped"


class UserRole(StrEnum):
    ADMIN = "admin"
    QA_LEAD = "qa_lead"
    DEVELOPER = "developer"
    VIEWER = "viewer"

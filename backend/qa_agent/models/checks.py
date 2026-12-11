"""Intermediate structured outputs used inside tester nodes."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def _path_only(value: str) -> str:
    # A path, never a URL: one leading slash, so "//evil.com/x" and "http://..." fail.
    if not value.startswith("/") or value.startswith("//") or "://" in value:
        raise ValueError("path must start with a single '/' and must not be a full URL")
    return value


class ApiCheck(BaseModel):
    """One HTTP check the API tester will run for a test case."""

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
    path: str
    body: str | None = None
    expected_status: int = Field(ge=100, le=599)

    @field_validator("path")
    @classmethod
    def path_only(cls, value: str) -> str:
        return _path_only(value)


SecurityCheckId = Literal[
    "https",
    "security_headers",
    "server_banner",
    "cors",
    "cookie_flags",
    "directory_listing",
    "error_leak",
    "exposed_files",
]


class SecurityCheck(BaseModel):
    """Which safe, read-only security checks to run for a test case. The checks
    themselves are fixed code; the model only chooses among them."""

    check_ids: list[SecurityCheckId] = Field(min_length=1, max_length=8)
    path: str = "/"
    # For `exposed_files`: only these files, when the test case names specific ones.
    files: (
        list[
            Literal[
                "/.env",
                "/.git/config",
                "/.git/HEAD",
                "/server-status",
                "/phpinfo.php",
                "/wp-config.php.bak",
            ]
        ]
        | None
    ) = None

    @field_validator("path")
    @classmethod
    def path_only(cls, value: str) -> str:
        return _path_only(value)


class PerfCheck(BaseModel):
    """A light latency probe: a few sequential GETs, not a load test."""

    path: str
    samples: int = Field(default=5, ge=3, le=10)
    max_p95_ms: int = Field(default=1000, ge=100, le=10_000)
    expected_status: int = Field(default=200, ge=100, le=599)

    @field_validator("path")
    @classmethod
    def path_only(cls, value: str) -> str:
        return _path_only(value)


class BrowserStep(BaseModel):
    action: Literal["click", "fill", "expect_text", "expect_url_contains", "expect_title_contains"]
    target: str | None = Field(default=None, max_length=120)  # visible text, label or placeholder
    value: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def needs(self):
        if self.action in ("click", "fill") and not self.target:
            raise ValueError(f"{self.action} needs a target")
        if self.action != "click" and not self.value:
            raise ValueError(f"{self.action} needs a value")
        return self


class FunctionalCheck(BaseModel):
    """One scenario in a real browser: open a page, do a few steps, check what shows."""

    path: str = "/"
    steps: list[BrowserStep] = Field(default_factory=list, max_length=8)

    @field_validator("path")
    @classmethod
    def path_only(cls, value: str) -> str:
        return _path_only(value)

"""Intermediate structured outputs used inside tester nodes."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ApiCheck(BaseModel):
    """One HTTP check the API tester will run for a test case."""

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
    path: str
    body: str | None = None
    expected_status: int = Field(ge=100, le=599)

    @field_validator("path")
    @classmethod
    def path_only(cls, value: str) -> str:
        # A path, never a URL: one leading slash, so "//evil.com/x" and "http://..." fail.
        if not value.startswith("/") or value.startswith("//") or "://" in value:
            raise ValueError("path must start with a single '/' and must not be a full URL")
        return value

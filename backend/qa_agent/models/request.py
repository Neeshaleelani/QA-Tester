"""TR-01: a test request. TR-05: production is never accepted."""

import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, HttpUrl, TypeAdapter

from qa_agent.config.settings import settings
from qa_agent.models.enums import Environment, TestType

_http_url = TypeAdapter(HttpUrl)

# Validated as a real http(s) URL, but kept as a plain string: graph state is saved in
# checkpoints, which can only store plain data (a pydantic Url object cannot be saved).
HttpUrlStr = Annotated[str, AfterValidator(lambda v: str(_http_url.validate_python(v)))]


_GITHUB_REPO = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?(\.git)?/?$")


def _check_repo(value: str) -> str:
    value = value.strip()
    if not _GITHUB_REPO.match(value):
        raise ValueError("repo_url must look like https://github.com/<owner>/<repository>")
    return value.removesuffix("/")


# Only public GitHub repositories, cloned read-only. Anything else is refused at the edge.
GithubRepoStr = Annotated[str, AfterValidator(_check_repo)]


class Budgets(BaseModel):
    token_budget: int = Field(default=settings.default_token_budget, gt=0)
    tool_call_budget: int = Field(default=settings.default_tool_call_budget, gt=0)


class TestRequest(BaseModel):
    __test__ = False

    target_url: HttpUrlStr
    environment: Environment  # an invalid value such as "production" fails validation
    scope: list[TestType] = Field(min_length=1)
    # A NAME of a secret in the vault, never the secret itself.
    credentials_ref: str | None = None
    budgets: Budgets = Budgets()
    approval_required: bool = True
    # Optional: the site's public source repository, scanned by code (no model, no execution).
    repo_url: GithubRepoStr | None = None

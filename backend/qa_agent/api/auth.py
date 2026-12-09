"""Bearer-token authentication and role checks.

Tokens come from configuration (``QA_API_TOKENS``) and map to a name and a role. With
no tokens configured nobody can call the API: it fails closed. A real identity
provider (SSO) replaces this later behind the same ``current_user`` dependency.
"""

import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from qa_agent.models.enums import UserRole


@dataclass(frozen=True)
class User:
    name: str
    role: UserRole


# Declares the bearer scheme in the OpenAPI document, so Swagger shows an "Authorize" button.
# auto_error=False: we return our own 401 with a clear message.
_bearer = HTTPBearer(auto_error=False, description="A token from QA_API_TOKENS")


def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = credentials.credentials
    found = None
    for known, info in request.app.state.settings.api_tokens.items():
        # Compare every token in constant time, so timing reveals nothing about a near miss.
        if hmac.compare_digest(known.encode(), token.encode()):
            found = info
    if found is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "invalid token", headers={"WWW-Authenticate": "Bearer"}
        )
    return User(name=found.name, role=found.role)


def require(*roles: UserRole):
    """Dependency factory: the caller must hold one of ``roles``."""

    def check(user: Annotated[User, Depends(current_user)]) -> User:
        if user.role not in roles:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, f"role '{user.role.value}' is not allowed"
            )
        return user

    return check


ALL = tuple(UserRole)
LEADS = (UserRole.QA_LEAD, UserRole.ADMIN)
ADMIN = (UserRole.ADMIN,)
ENGINEERS = (UserRole.DEVELOPER, UserRole.QA_LEAD, UserRole.ADMIN)

# Built once, so route signatures stay simple:  user: auth.User = auth.AS_LEAD
AS_ANY = Depends(require(*ALL))
AS_LEAD = Depends(require(*LEADS))
AS_ADMIN = Depends(require(*ADMIN))
AS_ENGINEER = Depends(require(*ENGINEERS))

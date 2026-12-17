"""Shared API dependencies (auth, role checks, trusted principal).

Centralizes reusable FastAPI dependencies so endpoint modules can import them
without circular imports. ``get_current_user`` and ``require_role`` were
originally defined in ``endpoints/auth.py`` and are re-exported here for
backwards compatibility.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID  # noqa: TC003 - FastAPI resolves this at runtime

from fastapi import Depends

from app.api.v1.endpoints.auth import (
    get_current_user,
    get_current_workspace_id,
    require_role,
)
from app.core.principal import CHANNEL_API, Principal, principal_from_user
from app.schemas.user import UserResponse

__all__ = [
    "CurrentPrincipal",
    "get_current_user",
    "get_principal",
    "require_role",
]


async def get_principal(
    current_user: Annotated[UserResponse, Depends(get_current_user)],
    workspace_id: Annotated[UUID, Depends(get_current_workspace_id)],
) -> Principal:
    """Build the trusted :class:`Principal` for one API request.

    Every input comes from the verified session:

    * ``actor_id`` and ``role`` from the user row resolved from the bearer token
      (``get_current_user`` returns 401 when the token is missing or invalid);
    * ``workspace_id`` from the workspace bound to that user
      (``get_current_workspace_id`` deliberately ignores ``X-Workspace-Id`` so a
      caller cannot select another tenant);
    * ``channel`` is fixed to ``api`` here, so the audit ``source`` is decided by
      the transport and not by the payload.

    Nothing is read from the request body, query string or a custom header, which
    is what makes the resulting identity unspoofable at this layer.

    An unverified identity never reaches a business service: a missing or invalid
    token raises through ``get_current_user`` and becomes 401 before this
    coroutine runs.
    """
    return principal_from_user(
        user_id=str(current_user.id),
        role=current_user.role,
        workspace_id=workspace_id,
        channel=CHANNEL_API,
    )


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]

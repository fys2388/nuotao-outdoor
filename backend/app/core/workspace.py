"""Workspace helpers.

M1 uses a single seeded default workspace; the ``X-Workspace-Id`` header is
accepted already so the schema does not need changes when multi-market
workspaces are enabled (roadmap Phase 2+).

Access-control note (R2-C B1 R3 / P0-1): the current schema has **no
workspace-membership table** - ``Workspace`` holds metadata only and ``User``
has no workspace link - so there is no existing authorization dependency to
reuse. The minimal, table-free policy implemented here is:

- the default workspace is readable by every authenticated member (preserves the
  existing single-tenant behaviour), and
- any other workspace requires the ``admin`` role.

This stops a forged ``X-Workspace-Id`` header from reading another tenant's
data while adding no ORM table.
"""

from uuid import UUID

from fastapi import Header, HTTPException, status

DEFAULT_WORKSPACE_ID = UUID("00000000-0000-0000-0000-000000000001")


async def get_workspace_id(
    x_workspace_id: str | None = Header(default=None),
) -> UUID:
    """Return the workspace id from the header or the default workspace."""
    if x_workspace_id:
        return UUID(x_workspace_id)
    return DEFAULT_WORKSPACE_ID


def assert_workspace_access(workspace_id: UUID, role: str | None) -> None:
    """Raise 403 unless the caller may read the requested workspace.

    Table-free policy: the default workspace is readable by any authenticated
    member (existing behaviour); a non-default workspace requires ``admin``.
    Callers must already be authenticated before invoking this check.
    """
    if workspace_id == DEFAULT_WORKSPACE_ID:
        return
    if role == "admin":
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="not a member of the requested workspace",
    )

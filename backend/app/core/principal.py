"""Trusted authorization context for business operations.

Every state-changing OMS call takes a :class:`Principal` built by the
authentication layer from the verified token, never from request fields. This is
what makes ``actor_type``, ``actor_id``, ``source`` and the permission checks
trustworthy: a client cannot claim to be an operator, cannot claim a permission,
and cannot claim to be a human doing a manual override.

The rules this module exists to enforce:

* identity, workspace, roles and permissions come from the verified session;
* recovery of a failed order needs its own permission
  (:data:`PERM_OMS_RECOVER_FAILED`), not merely "can update status";
* manual override needs its own permission (:data:`PERM_OMS_MANUAL_OVERRIDE`);
* the audit ``source`` is derived here from the caller's channel, so a request
  body can never label itself ``manual_override`` or ``webhook``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from uuid import UUID

# --------------------------------------------------------------------------- #
# Permission codes
# --------------------------------------------------------------------------- #

PERM_OMS_STATUS_READ: str = "oms.order.status.read"
PERM_OMS_STATUS_UPDATE: str = "oms.order.status.update"
PERM_OMS_BATCH_STATUS: str = "oms.order.batch.status"
PERM_OMS_RECOVER_FAILED: str = "oms.order.recover_failed"
PERM_OMS_MANUAL_OVERRIDE: str = "oms.order.manual_override"

#: Channel a call arrived through. The audit ``source`` column is derived from
#: this value, so it must come from the transport, never from the payload.
CHANNEL_API: str = "api"
CHANNEL_BATCH: str = "batch"
CHANNEL_WEBHOOK: str = "webhook"
CHANNEL_SYSTEM: str = "system"
CHANNEL_ADMIN_UI: str = "admin"

_SOURCE_BY_CHANNEL: dict[str, str] = {
    CHANNEL_API: "api",
    CHANNEL_BATCH: "batch",
    CHANNEL_WEBHOOK: "webhook",
    CHANNEL_SYSTEM: "system",
    CHANNEL_ADMIN_UI: "admin",
}

#: The audit source used when a human resolves an ``unknown`` status.
SOURCE_MANUAL_OVERRIDE: str = "manual_override"

_OPERATOR_PERMISSIONS: frozenset[str] = frozenset(
    {
        PERM_OMS_STATUS_READ,
        PERM_OMS_STATUS_UPDATE,
        PERM_OMS_BATCH_STATUS,
    }
)

_ADMIN_PERMISSIONS: frozenset[str] = _OPERATOR_PERMISSIONS | frozenset(
    {
        PERM_OMS_RECOVER_FAILED,
        PERM_OMS_MANUAL_OVERRIDE,
    }
)

#: Role → permission set. ``admin`` is the only role that may reopen a failed
#: order or resolve an unknown status; ``operations`` runs the normal lifecycle.
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "admin": _ADMIN_PERMISSIONS,
    "operations": _OPERATOR_PERMISSIONS,
    "operator": _OPERATOR_PERMISSIONS,
    "viewer": frozenset({PERM_OMS_STATUS_READ}),
}


class ActorType(StrEnum):
    """Who performed the action, as established by the server."""

    USER = "user"
    SYSTEM = "system"
    AGENT = "agent"
    INTEGRATION = "integration"


class PermissionDeniedError(Exception):
    """The verified principal lacks the permission for this operation."""

    code = "PERMISSION_DENIED"

    def __init__(self, permission: str, *, actor_id: str) -> None:
        super().__init__(f"{actor_id} is not permitted to perform {permission}")
        self.permission = permission
        self.actor_id = actor_id


@dataclass(frozen=True, slots=True)
class Principal:
    """A verified caller.

    Instances are built only by :func:`principal_from_user` (or an equivalent
    trusted adapter such as the webhook authenticator). Business services accept
    a ``Principal`` instead of loose ``actor_id`` / ``actor_type`` / ``source``
    arguments precisely so those values cannot be spoofed from a request body.
    """

    actor_id: str
    actor_type: ActorType
    workspace_id: UUID
    roles: frozenset[str] = field(default_factory=frozenset)
    permissions: frozenset[str] = field(default_factory=frozenset)
    channel: str = CHANNEL_API

    def has(self, permission: str) -> bool:
        return permission in self.permissions

    def require(self, permission: str) -> None:
        if permission not in self.permissions:
            raise PermissionDeniedError(permission, actor_id=self.actor_id)

    def require_any(self, *permissions: str) -> None:
        if not any(p in self.permissions for p in permissions):
            raise PermissionDeniedError(permissions[0], actor_id=self.actor_id)

    @property
    def audit_source(self) -> str:
        """Audit ``source`` for an ordinary transition on this channel."""
        return _SOURCE_BY_CHANNEL.get(self.channel, "api")

    def is_human(self) -> bool:
        return self.actor_type is ActorType.USER


def permissions_for_roles(roles: frozenset[str] | set[str]) -> frozenset[str]:
    granted: set[str] = set()
    for role in roles:
        granted.update(ROLE_PERMISSIONS.get(role.lower(), frozenset()))
    return frozenset(granted)


def principal_from_user(
    *,
    user_id: str,
    role: str | None,
    workspace_id: UUID,
    channel: str = CHANNEL_API,
    extra_permissions: frozenset[str] | None = None,
) -> Principal:
    """Build a principal from the authenticated user record.

    ``role`` is the value stored on the user row after token verification; it is
    never taken from the request. Additional permissions may be layered on by a
    caller that has already verified something more specific.
    """
    roles = frozenset({role.lower()}) if role else frozenset({"viewer"})
    permissions = permissions_for_roles(roles)
    if extra_permissions:
        permissions = permissions | extra_permissions
    return Principal(
        actor_id=str(user_id),
        actor_type=ActorType.USER,
        workspace_id=workspace_id,
        roles=roles,
        permissions=permissions,
        channel=channel,
    )


def principal_from_system(
    *,
    name: str,
    workspace_id: UUID,
    actor_type: ActorType = ActorType.SYSTEM,
    channel: str = CHANNEL_SYSTEM,
    permissions: frozenset[str] | None = None,
) -> Principal:
    """Build a principal for a server-side worker (sync job, consumer).

    A system principal never receives the manual-override or recovery
    permissions: those belong to a human decision.
    """
    granted = (
        permissions
        if permissions is not None
        else frozenset({PERM_OMS_STATUS_UPDATE, PERM_OMS_STATUS_READ})
    )
    granted = granted - {PERM_OMS_RECOVER_FAILED, PERM_OMS_MANUAL_OVERRIDE}
    return Principal(
        actor_id=name,
        actor_type=actor_type,
        workspace_id=workspace_id,
        roles=frozenset({actor_type.value}),
        permissions=granted,
        channel=channel,
    )


def principal_from_integration(
    *,
    name: str,
    workspace_id: UUID,
    channel: str = CHANNEL_WEBHOOK,
    permissions: frozenset[str] | None = None,
) -> Principal:
    """Build a principal for a verified external webhook."""
    granted = (
        permissions
        if permissions is not None
        else frozenset({PERM_OMS_STATUS_UPDATE, PERM_OMS_STATUS_READ})
    )
    granted = granted - {PERM_OMS_RECOVER_FAILED, PERM_OMS_MANUAL_OVERRIDE}
    return Principal(
        actor_id=name,
        actor_type=ActorType.INTEGRATION,
        workspace_id=workspace_id,
        roles=frozenset({"integration"}),
        permissions=granted,
        channel=channel,
    )

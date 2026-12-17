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

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from uuid import UUID

from app.core.identity import (
    PermissionDeniedError as _IdentityPermissionDeniedError,
)

# --------------------------------------------------------------------------- #
# Permission codes
# --------------------------------------------------------------------------- #

PERM_OMS_STATUS_READ: str = "oms.order.status.read"
PERM_OMS_STATUS_UPDATE: str = "oms.order.status.update"
PERM_OMS_BATCH_STATUS: str = "oms.order.batch.status"
PERM_OMS_RECOVER_FAILED: str = "oms.order.recover_failed"
PERM_OMS_MANUAL_OVERRIDE: str = "oms.order.manual_override"

#: Taking data out of the system. Kept separate from the read permissions so a
#: role can inspect a result in the UI without being able to file it away: an
#: export leaves the audit boundary the read path stays inside.
PERM_OMS_EXPORT: str = "oms.order.export"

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

#: Export follows the role scope the existing order export already uses.
#: ``export_unified_orders`` guards on ``require_role("operator")``, which admits
#: exactly ``admin`` and ``operator``; ``operations`` is refused there today. So
#: the batch export grants the new permission to those two roles only, and
#: ``operations`` keeps the read path it already had. Granting it to
#: ``operations`` would have widened who can take data out of the system, which
#: is not what this phase was authorised to do.
_OPERATOR_WITH_EXPORT: frozenset[str] = _OPERATOR_PERMISSIONS | frozenset(
    {PERM_OMS_EXPORT}
)

_ADMIN_PERMISSIONS: frozenset[str] = _OPERATOR_WITH_EXPORT | frozenset(
    {
        PERM_OMS_RECOVER_FAILED,
        PERM_OMS_MANUAL_OVERRIDE,
    }
)

#: Role → permission set. ``admin`` is the only role that may reopen a failed
#: order or resolve an unknown status; ``operations`` runs the normal lifecycle.
#: ``system`` and ``integration`` are machine identities: they get the ordinary
#: lifecycle but never the two human-only permissions, which the constructor
#: strips regardless of what is listed here.
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "admin": _ADMIN_PERMISSIONS,
    "operations": _OPERATOR_PERMISSIONS,
    "operator": _OPERATOR_WITH_EXPORT,
    "system": _OPERATOR_PERMISSIONS,
    "integration": _OPERATOR_PERMISSIONS,
    "viewer": frozenset({PERM_OMS_STATUS_READ}),
}


class ActorType(StrEnum):
    """Who performed the action, as established by the server."""

    USER = "user"
    SYSTEM = "system"
    AGENT = "agent"
    INTEGRATION = "integration"


class PermissionDeniedError(_IdentityPermissionDeniedError):
    """The verified principal lacks the permission for this operation.

    Subclasses :class:`app.core.identity.PermissionDeniedError` so the existing
    FastAPI handler in ``app.main`` maps it to 403 without a second handler
    being registered. The extra attributes carry the denied permission and the
    actor for structured logging.
    """

    code = "PERMISSION_DENIED"

    def __init__(self, permission: str, *, actor_id: str) -> None:
        super().__init__(f"{actor_id} is not permitted to perform {permission}")
        self.permission = permission
        self.actor_id = actor_id


#: Sentinel that only this module holds. Constructing a :class:`Principal`
#: without it is a programming error, which keeps the permission set out of
#: reach of any code that merely imports the class.
_SEAL: object = object()

#: Permissions that a non-human principal may never hold, enforced at
#: construction so a worker cannot be handed a human decision by accident.
_HUMAN_ONLY: frozenset[str] = frozenset(
    {PERM_OMS_RECOVER_FAILED, PERM_OMS_MANUAL_OVERRIDE}
)


@dataclass(frozen=True, slots=True, init=False)
class Principal:
    """A verified caller.

    ``__init__`` refuses to run without the module-private seal, and the
    permission set is *derived* from ``roles`` rather than accepted as an
    argument. Both choices make the obvious spoof — ``Principal(permissions=
    {PERM_OMS_MANUAL_OVERRIDE})`` — fail loudly instead of silently granting
    authority.

    Instances are produced by :func:`principal_from_user`,
    :func:`principal_from_system` or :func:`principal_from_integration`; the
    FastAPI layer (1-B1) builds them from the verified token only.
    """

    actor_id: str
    actor_type: ActorType
    workspace_id: UUID
    roles: frozenset[str]
    permissions: frozenset[str]
    channel: str

    def __init__(
        self,
        *,
        actor_id: str,
        actor_type: ActorType,
        workspace_id: UUID,
        roles: frozenset[str],
        channel: str,
        _seal: object,
    ) -> None:
        if _seal is not _SEAL:
            raise TypeError(
                "Principal cannot be constructed directly; use "
                "principal_from_user / principal_from_system / "
                "principal_from_integration"
            )
        granted = permissions_for_roles(roles)
        if actor_type is not ActorType.USER:
            # A worker or integration is never allowed to hold a human decision.
            granted = granted - _HUMAN_ONLY
        object.__setattr__(self, "actor_id", actor_id)
        object.__setattr__(self, "actor_type", actor_type)
        object.__setattr__(self, "workspace_id", workspace_id)
        object.__setattr__(self, "roles", frozenset(roles))
        object.__setattr__(self, "permissions", granted)
        object.__setattr__(self, "channel", channel)

    def has(self, permission: str) -> bool:
        return permission in self.permissions

    def require(self, permission: str) -> None:
        if permission not in self.permissions:
            raise PermissionDeniedError(permission, actor_id=self.actor_id)

    def require_all(self, *permissions: str) -> None:
        """Every listed permission is required, not merely one of them."""
        for permission in permissions:
            self.require(permission)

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
    """Map roles to permissions.

    An unrecognised role grants nothing, so a typo or an attacker-supplied role
    string cannot widen access.
    """
    granted: set[str] = set()
    for role in roles:
        granted.update(ROLE_PERMISSIONS.get(str(role).lower(), frozenset()))
    return frozenset(granted)


def _build(
    *,
    actor_id: str,
    actor_type: ActorType,
    workspace_id: UUID,
    roles: frozenset[str],
    channel: str,
) -> Principal:
    return Principal(
        actor_id=actor_id,
        actor_type=actor_type,
        workspace_id=workspace_id,
        roles=roles,
        channel=channel,
        _seal=_SEAL,
    )


def principal_from_user(
    *,
    user_id: str,
    role: str | None,
    workspace_id: UUID,
    channel: str = CHANNEL_API,
) -> Principal:
    """Build a principal from the authenticated user record.

    ``user_id``, ``role`` and ``workspace_id`` must come from the verified token
    (or the server-side user row it resolved to) — never from a request body,
    query string or custom header. ``role`` drives the permission set; there is
    no parameter for permissions themselves.
    """
    roles = frozenset({(role or "").lower()}) if role else frozenset()
    return _build(
        actor_id=str(user_id),
        actor_type=ActorType.USER,
        workspace_id=workspace_id,
        roles=roles,
        channel=channel,
    )


def principal_from_system(
    *,
    name: str,
    workspace_id: UUID,
    actor_type: ActorType = ActorType.SYSTEM,
    channel: str = CHANNEL_SYSTEM,
    roles: frozenset[str] | None = None,
) -> Principal:
    """Build a principal for a server-side worker (sync job, consumer).

    Human-only permissions are stripped during construction, so passing a role
    that would otherwise grant them has no effect.
    """
    effective_roles = roles if roles is not None else frozenset({actor_type.value})
    return _build(
        actor_id=name,
        actor_type=actor_type,
        workspace_id=workspace_id,
        roles=frozenset(effective_roles),
        channel=channel,
    )


def principal_from_integration(
    *,
    name: str,
    workspace_id: UUID,
    channel: str = CHANNEL_WEBHOOK,
    roles: frozenset[str] | None = None,
) -> Principal:
    """Build a principal for a verified external webhook."""
    effective_roles = roles if roles is not None else frozenset({"integration"})
    return _build(
        actor_id=name,
        actor_type=ActorType.INTEGRATION,
        workspace_id=workspace_id,
        roles=frozenset(effective_roles),
        channel=channel,
    )

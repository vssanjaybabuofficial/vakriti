"""Central authorisation: authorize(user, action, resource).

Scope by role (contract section 1):
  citizen           - own clients, cases and conversations (resource owner_user_id == user.id)
  csc_operator      - everything with their csc_id
  district_officer  - everything with their district_id
  platform_admin    - everything
Some actions are limited to particular roles whatever the scope (STAFF_ACTIONS)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.auth.errors import forbidden
from app.auth.users import AuthUser

# action -> roles allowed to perform it at all (still scope-checked afterwards)
STAFF_ACTIONS: dict[str, frozenset[str]] = {
    "clear_hold": frozenset({"csc_operator", "district_officer", "platform_admin"}),
    "list_clients": frozenset({"csc_operator", "district_officer", "platform_admin"}),
    "create_client": frozenset({"csc_operator", "platform_admin"}),
    "view_flags": frozenset({"district_officer", "platform_admin"}),
    "wa_import": frozenset({"csc_operator", "platform_admin"}),
    "officer": frozenset({"district_officer", "platform_admin"}),
    "admin": frozenset({"platform_admin"}),
}

# District officers review: they read everything in their district and may hold / clear holds and resolve
# checkpoints, but never write on a client or case (no consents, portal links, facts, documents or drafts).
OFFICER_ACTIONS = frozenset({"read", "clear_hold", "hold", "hitl", *STAFF_ACTIONS})


@dataclass(frozen=True)
class Scope:
    owner_user_id: str | None = None
    csc_id: str | None = None
    district_id: str | None = None
    kind: str = "resource"
    id: str | None = None


def scope_of(resource: Any) -> Scope:
    """Clients and cases carry their own scope columns; anything else is resolved to its client by the caller."""
    if isinstance(resource, Scope):
        return resource
    return Scope(owner_user_id=getattr(resource, "owner_user_id", None), csc_id=getattr(resource, "csc_id", None),
                 district_id=getattr(resource, "district_id", None), kind=type(resource).__name__.lower(),
                 id=getattr(resource, "id", None))


def allowed(user: AuthUser, action: str, resource: Any = None) -> bool:
    if user.legacy or user.role == "platform_admin":
        return True
    roles = STAFF_ACTIONS.get(action)
    if roles is not None and user.role not in roles:
        return False
    if user.role == "district_officer" and action not in OFFICER_ACTIONS:
        return False
    if resource is None:
        return True
    sc = scope_of(resource)
    if user.role == "citizen":
        return sc.owner_user_id is not None and sc.owner_user_id == user.id
    if user.role == "csc_operator":
        return sc.csc_id is not None and sc.csc_id == user.csc_id
    if user.role == "district_officer":
        return sc.district_id is not None and sc.district_id == user.district_id
    return False


def authorize(user: AuthUser, action: str, resource: Any = None) -> None:
    """Raise 403 (contract error format) unless `user` may perform `action` on `resource`."""
    if not allowed(user, action, resource):
        raise forbidden("forbidden", f"not allowed to {action.replace('_', ' ')} this {scope_of(resource).kind}"
                        if resource is not None else f"not allowed to {action.replace('_', ' ')}")

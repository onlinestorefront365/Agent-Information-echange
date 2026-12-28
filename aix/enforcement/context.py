"""Execution context derived exclusively from a verified AIX grant.

Adapted from Quik ``agent_tool_middleware/models.py`` (``ExecutionContext``).
Changes: Quik's host-injected ``roles`` and per-session ``max_tool_calls`` are
removed. Authority is the verified grant's actions and resources, and budget is
enforced by the AIX kernel, so ambient roles can never widen or override a grant.
The constructor is closed: a context can only be created from a grant that the
kernel has just authorized.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from aix.core import Grant

_ISSUER = object()


@dataclass(frozen=True)
class ExecutionContext:
    request_id: str
    grant_id: str
    agent_id: str
    principal_id: str
    task_id: str
    tenant_id: str
    actions: frozenset[str]
    resources: frozenset[str]
    trace_id: str
    _issuer: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._issuer is not _ISSUER:
            raise TypeError("ExecutionContext can only be created from a verified AIX grant")

    @classmethod
    def from_grant(cls, grant: Grant, *, request_id: str, tenant_id: str) -> "ExecutionContext":
        if not tenant_id or not isinstance(tenant_id, str):
            raise ValueError("a non-empty tenant id is required")
        return cls(
            request_id=request_id, grant_id=grant.grant_id, agent_id=grant.agent_id,
            principal_id=grant.principal_id, task_id=grant.task_id, tenant_id=tenant_id,
            actions=grant.actions, resources=grant.resources,
            trace_id=str(uuid.uuid4()), _issuer=_ISSUER,
        )

"""AIX Zero-Trust reference kernel.

This is an executable reference implementation, not a production identity provider.
The caller identity must be injected by a trusted transport authenticator. HMAC is
used to keep the example dependency-free; production deployments should use
asymmetric signatures backed by a KMS/HSM and durable, replicated state.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import secrets
import threading
from typing import Callable, FrozenSet, Optional


class AIXError(Exception):
    """Base class for denied or invalid AIX operations."""


class Denied(AIXError):
    """An operation failed a Zero-Trust enforcement check."""


class ReplayDetected(Denied):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _canonical(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


@dataclass(frozen=True)
class Grant:
    grant_id: str
    agent_id: str
    principal_id: str
    task_id: str
    parent_task_id: Optional[str]
    parent_grant_id: Optional[str]
    actions: FrozenSet[str]
    resources: FrozenSet[str]
    issued_at: datetime
    not_before: datetime
    expires_at: datetime
    policy_version: str
    signature: str = ""

    def payload(self) -> dict:
        return {
            "grant_id": self.grant_id,
            "agent_id": self.agent_id,
            "principal_id": self.principal_id,
            "task_id": self.task_id,
            "parent_task_id": self.parent_task_id,
            "parent_grant_id": self.parent_grant_id,
            "actions": sorted(self.actions),
            "resources": sorted(self.resources),
            "issued_at": _iso(self.issued_at),
            "not_before": _iso(self.not_before),
            "expires_at": _iso(self.expires_at),
            "policy_version": self.policy_version,
        }


@dataclass(frozen=True)
class AuthorizationRequest:
    request_id: str
    nonce: str
    agent_id: str
    grant_id: str
    task_id: str
    action: str
    resource: str
    requested_at: datetime
    policy_version: str


@dataclass(frozen=True)
class AuditEvent:
    sequence: int
    event_type: str
    occurred_at: datetime
    details: dict
    previous_hash: str
    event_hash: str


class HMACGrantSigner:
    """Development signer. Keep keys outside source control and rotate them."""

    def __init__(self, key: bytes):
        if len(key) < 32:
            raise ValueError("HMAC key must contain at least 32 bytes")
        self._key = key

    def sign(self, payload: dict) -> str:
        return hmac.new(self._key, _canonical(payload), hashlib.sha256).hexdigest()

    def verify(self, payload: dict, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


class MemoryState:
    """Thread-safe demo state. Replace with transactional durable storage in production."""

    def __init__(self):
        self.lock = threading.RLock()
        self.grants: dict[str, Grant] = {}
        self.revoked: set[str] = set()
        self.used_nonces: set[str] = set()
        self.audit: list[AuditEvent] = []

    def append_audit(self, event_type: str, details: dict, now: datetime) -> AuditEvent:
        previous = self.audit[-1].event_hash if self.audit else "0" * 64
        sequence = len(self.audit) + 1
        body = {
            "sequence": sequence,
            "event_type": event_type,
            "occurred_at": _iso(now),
            "details": details,
            "previous_hash": previous,
        }
        digest = hashlib.sha256(_canonical(body)).hexdigest()
        event = AuditEvent(sequence, event_type, now, details, previous, digest)
        self.audit.append(event)
        return event


class AIX:
    """Policy enforcement, delegation, revocation, and mediated execution."""

    def __init__(
        self,
        signer: HMACGrantSigner,
        state: Optional[MemoryState] = None,
        policy_version: str = "aix-policy-v1",
        max_delegation_depth: int = 8,
    ):
        self.signer = signer
        self.state = state or MemoryState()
        self.policy_version = policy_version
        self.max_delegation_depth = max_delegation_depth

    def _signed(self, grant: Grant) -> Grant:
        return Grant(**{**asdict(grant), "signature": self.signer.sign(grant.payload())})

    def issue_root_grant(
        self,
        *,
        authority_id: str,
        agent_id: str,
        principal_id: str,
        task_id: str,
        actions: set[str],
        resources: set[str],
        not_before: datetime,
        expires_at: datetime,
        now: Optional[datetime] = None,
    ) -> Grant:
        """Administrative entry point; never expose directly to ordinary agents."""
        now = now or utc_now()
        if not authority_id or not agent_id or not principal_id or not task_id:
            raise ValueError("authority, agent, principal, and task identifiers are required")
        if not actions or not resources or expires_at <= not_before or not_before < now:
            raise ValueError("invalid root grant scope or validity window")
        grant = self._signed(Grant(
            grant_id=secrets.token_urlsafe(18), agent_id=agent_id,
            principal_id=principal_id, task_id=task_id, parent_task_id=None,
            parent_grant_id=None, actions=frozenset(actions),
            resources=frozenset(resources), issued_at=now,
            not_before=not_before, expires_at=expires_at,
            policy_version=self.policy_version,
        ))
        with self.state.lock:
            self.state.grants[grant.grant_id] = grant
            self.state.append_audit("root_grant_issued", {
                "authority_id": authority_id, "grant_id": grant.grant_id,
                "agent_id": agent_id, "task_id": task_id,
            }, now)
        return grant

    def delegate(
        self,
        *,
        authenticated_agent_id: str,
        parent_grant_id: str,
        child_agent_id: str,
        child_task_id: str,
        actions: set[str],
        resources: set[str],
        not_before: datetime,
        expires_at: datetime,
        now: Optional[datetime] = None,
    ) -> Grant:
        now = now or utc_now()
        with self.state.lock:
            parent = self._get_valid_grant(parent_grant_id, now)
            if parent.agent_id != authenticated_agent_id:
                raise Denied("authenticated caller is not the parent grant holder")
            if "delegate" not in parent.actions:
                raise Denied("parent grant does not permit delegation")
            if not actions or not resources:
                raise Denied("delegation scope cannot be empty")
            if not actions.issubset(parent.actions - {"delegate"}):
                raise Denied("child actions exceed parent authority")
            if not resources.issubset(parent.resources):
                raise Denied("child resources exceed parent authority")
            if not_before < max(now, parent.not_before) or expires_at > parent.expires_at or expires_at <= not_before:
                raise Denied("child temporal window exceeds parent validity")
            if not child_agent_id or not child_task_id or child_task_id == parent.task_id:
                raise Denied("invalid child identity or task")
            if self._depth(parent) >= self.max_delegation_depth:
                raise Denied("maximum delegation depth exceeded")
            child = self._signed(Grant(
                grant_id=secrets.token_urlsafe(18), agent_id=child_agent_id,
                principal_id=parent.principal_id, task_id=child_task_id,
                parent_task_id=parent.task_id, parent_grant_id=parent.grant_id,
                actions=frozenset(actions), resources=frozenset(resources),
                issued_at=now, not_before=not_before, expires_at=expires_at,
                policy_version=self.policy_version,
            ))
            self.state.grants[child.grant_id] = child
            self.state.append_audit("delegation_issued", {
                "parent_grant_id": parent.grant_id, "child_grant_id": child.grant_id,
                "parent_task_id": parent.task_id, "child_task_id": child.task_id,
                "child_agent_id": child_agent_id,
            }, now)
            return child

    def authorize(
        self,
        request: AuthorizationRequest,
        *,
        authenticated_agent_id: str,
        now: Optional[datetime] = None,
    ) -> Grant:
        """PEP entry point. Identity comes from the trusted transport, not request data."""
        now = now or utc_now()
        with self.state.lock:
            if not request.request_id or not request.nonce:
                raise Denied("request id and nonce are required")
            if request.nonce in self.state.used_nonces:
                raise ReplayDetected("nonce has already been used")
            if request.requested_at.tzinfo is None:
                raise Denied("request timestamp must be timezone-aware")
            if abs((now - request.requested_at).total_seconds()) > 60:
                raise Denied("request is stale or clock skew exceeds policy")
            grant = self._get_valid_grant(request.grant_id, now)
            if authenticated_agent_id != grant.agent_id or request.agent_id != authenticated_agent_id:
                raise Denied("authenticated identity does not match grant holder")
            if request.task_id != grant.task_id:
                raise Denied("task id does not match grant")
            if request.action not in grant.actions or request.resource not in grant.resources:
                raise Denied("action or resource is outside delegated scope")
            if request.policy_version != self.policy_version or grant.policy_version != self.policy_version:
                raise Denied("policy version mismatch")
            self.state.used_nonces.add(request.nonce)
            self.state.append_audit("authorization_allowed", {
                "request_id": request.request_id, "grant_id": grant.grant_id,
                "agent_id": authenticated_agent_id, "task_id": request.task_id,
                "action": request.action, "resource": request.resource,
            }, now)
            return grant

    def execute(
        self,
        request: AuthorizationRequest,
        *,
        authenticated_agent_id: str,
        operation: Callable[[], object],
        now: Optional[datetime] = None,
    ):
        """Mediated execution: operation is unreachable until authorization succeeds."""
        # Hold the revocation lock through the protected operation to close the
        # in-process authorization-to-execution race in this synchronous gateway.
        # Distributed deployments need leases or an equivalent transactional PEP.
        with self.state.lock:
            self.authorize(request, authenticated_agent_id=authenticated_agent_id, now=now)
            return operation()

    def revoke(self, grant_id: str, *, authority_id: str, now: Optional[datetime] = None) -> set[str]:
        """Revoke a grant and all known descendants under the same state lock."""
        now = now or utc_now()
        with self.state.lock:
            if grant_id not in self.state.grants:
                raise Denied("unknown grant")
            descendants = {grant_id}
            changed = True
            while changed:
                changed = False
                for candidate in self.state.grants.values():
                    if candidate.parent_grant_id in descendants and candidate.grant_id not in descendants:
                        descendants.add(candidate.grant_id)
                        changed = True
            self.state.revoked.update(descendants)
            self.state.append_audit("grant_revoked", {
                "authority_id": authority_id, "grant_id": grant_id,
                "revoked_grant_ids": sorted(descendants),
            }, now)
            return descendants

    def _depth(self, grant: Grant) -> int:
        depth, current = 0, grant
        while current.parent_grant_id:
            depth += 1
            parent = self.state.grants.get(current.parent_grant_id)
            if parent is None:
                raise Denied("broken delegation ancestry")
            current = parent
            if depth > self.max_delegation_depth:
                raise Denied("delegation ancestry exceeds maximum depth")
        return depth

    def _get_valid_grant(self, grant_id: str, now: datetime) -> Grant:
        grant = self.state.grants.get(grant_id)
        if grant is None:
            raise Denied("unknown grant")
        if grant_id in self.state.revoked:
            raise Denied("grant has been revoked")
        if not self.signer.verify(grant.payload(), grant.signature):
            raise Denied("grant signature is invalid")
        if grant.policy_version != self.policy_version:
            raise Denied("grant was issued under a different policy version")
        if now.tzinfo is None or now < grant.not_before or now >= grant.expires_at:
            raise Denied("grant is outside its temporal validity window")
        if grant.parent_grant_id:
            parent = self._get_valid_grant(grant.parent_grant_id, now)
            if grant.parent_task_id != parent.task_id:
                raise Denied("task lineage does not match parent grant")
            if grant.principal_id != parent.principal_id:
                raise Denied("principal changed across delegation")
            if not grant.actions.issubset(parent.actions - {"delegate"}):
                raise Denied("stored child grant exceeds parent actions")
            if not grant.resources.issubset(parent.resources):
                raise Denied("stored child grant exceeds parent resources")
            if grant.expires_at > parent.expires_at:
                raise Denied("child grant outlives parent grant")
        elif grant.parent_task_id is not None:
            raise Denied("root grant cannot contain a parent task")
        return grant

    def verify_audit_chain(self) -> bool:
        with self.state.lock:
            previous = "0" * 64
            for index, event in enumerate(self.state.audit, start=1):
                body = {
                    "sequence": event.sequence,
                    "event_type": event.event_type,
                    "occurred_at": _iso(event.occurred_at),
                    "details": event.details,
                    "previous_hash": previous,
                }
                expected = hashlib.sha256(_canonical(body)).hexdigest()
                if event.sequence != index or event.previous_hash != previous or not hmac.compare_digest(expected, event.event_hash):
                    return False
                previous = event.event_hash
            return True

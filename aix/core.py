"""AIX Zero-Trust reference enforcement kernel.

This module is a reference implementation. Production deployments must inject
authenticated identities from trusted middleware, protect signing keys outside
the process, use a shared durable database, and anchor audit checkpoints in an
independently controlled append-only service.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
from typing import Callable, Mapping


class AIXError(Exception):
    """Base class for AIX enforcement errors."""


class Denied(AIXError):
    """A protected operation was denied."""


class ReplayDetected(Denied):
    """A request nonce was already consumed."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _time(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def parameters_digest(parameters: Mapping[str, object]) -> str:
    return hashlib.sha256(_json(dict(parameters)).encode()).hexdigest()


@dataclass(frozen=True)
class Grant:
    grant_id: str
    agent_id: str
    principal_id: str
    task_id: str
    parent_task_id: str | None
    parent_grant_id: str | None
    actions: frozenset[str]
    resources: frozenset[str]
    budget_limit: int
    issued_at: datetime
    not_before: datetime
    expires_at: datetime
    policy_version: str
    signature: str = ""

    def payload(self) -> dict:
        return {
            "grant_id": self.grant_id, "agent_id": self.agent_id,
            "principal_id": self.principal_id, "task_id": self.task_id,
            "parent_task_id": self.parent_task_id,
            "parent_grant_id": self.parent_grant_id,
            "actions": sorted(self.actions), "resources": sorted(self.resources),
            "budget_limit": self.budget_limit, "issued_at": _time(self.issued_at),
            "not_before": _time(self.not_before), "expires_at": _time(self.expires_at),
            "policy_version": self.policy_version,
        }

    @classmethod
    def from_payload(cls, p: dict, signature: str) -> "Grant":
        parse = datetime.fromisoformat
        return cls(
            grant_id=p["grant_id"], agent_id=p["agent_id"],
            principal_id=p["principal_id"], task_id=p["task_id"],
            parent_task_id=p["parent_task_id"], parent_grant_id=p["parent_grant_id"],
            actions=frozenset(p["actions"]), resources=frozenset(p["resources"]),
            budget_limit=int(p["budget_limit"]), issued_at=parse(p["issued_at"]),
            not_before=parse(p["not_before"]), expires_at=parse(p["expires_at"]),
            policy_version=p["policy_version"], signature=signature,
        )


@dataclass(frozen=True)
class AuthorizationRequest:
    request_id: str
    nonce: str
    agent_id: str
    grant_id: str
    task_id: str
    action: str
    resource: str
    parameters_hash: str
    requested_at: datetime
    policy_version: str


class HMACSigner:
    """Dependency-free reference signer. Keep keys outside source control."""

    def __init__(self, key: bytes):
        if len(key) < 32:
            raise ValueError("signing key must contain at least 32 bytes")
        self._key = key

    def sign(self, payload: dict) -> str:
        return hmac.new(self._key, _json(payload).encode(), hashlib.sha256).hexdigest()

    def verify(self, payload: dict, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


class AIX:
    """Durable authorization, recursive delegation, budget, audit, and PEP."""

    def __init__(
        self, signer: HMACSigner, *, database: str,
        audit_key: bytes, trusted_authorities: set[str],
        authority_verifier: Callable[[str, bytes], bool],
        policy_version: str = "aix-policy-v1",
        clock: Callable[[], datetime] = utc_now,
        max_request_age_seconds: int = 60,
    ):
        if len(audit_key) < 32:
            raise ValueError("audit key must contain at least 32 bytes")
        if not database or database == ":memory:":
            raise ValueError("a durable SQLite database path is required")
        if not trusted_authorities or not callable(authority_verifier):
            raise ValueError("trusted authorities and a cryptographic authority verifier are required")
        self.signer = signer
        self._audit_key = audit_key
        self._authorities = frozenset(trusted_authorities)
        self._authority_verifier = authority_verifier
        self.policy_version = policy_version
        self._clock = clock
        self.max_request_age_seconds = max_request_age_seconds
        self._lock = threading.RLock()
        self._executors: dict[tuple[str, str], tuple[Callable[[Mapping[str, object]], object], int]] = {}
        self.db = sqlite3.connect(database, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS grants (
                grant_id TEXT PRIMARY KEY, payload TEXT NOT NULL, signature TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS revoked (
                grant_id TEXT PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS nonces (
                nonce TEXT PRIMARY KEY, request_id TEXT NOT NULL, consumed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS budgets (
                grant_id TEXT PRIMARY KEY, consumed INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS audit (
                sequence INTEGER PRIMARY KEY, event TEXT NOT NULL,
                previous_hash TEXT NOT NULL, event_hash TEXT NOT NULL
            );
        """)

    def close(self) -> None:
        with self._lock:
            self.db.close()

    def register_executor(
        self, *, action: str, resource: str,
        handler: Callable[[Mapping[str, object]], object], budget_cost: int = 1,
    ) -> None:
        """Register a host-owned operation. Agents cannot submit executable callables."""
        if not action or not resource or not callable(handler) or not isinstance(budget_cost, int) or budget_cost <= 0:
            raise ValueError("action, resource, and a callable host handler are required")
        with self._lock:
            key = (action, resource)
            if key in self._executors:
                raise ValueError("executor already registered for this action/resource")
            self._executors[key] = (handler, budget_cost)

    def _audit(self, event_type: str, details: dict) -> None:
        row = self.db.execute(
            "SELECT sequence, event_hash FROM audit ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        sequence = (row[0] + 1) if row else 1
        previous = row[1] if row else "0" * 64
        event = {"sequence": sequence, "type": event_type,
                 "at": _time(self._clock()), "details": details,
                 "previous_hash": previous}
        digest = hmac.new(self._audit_key, _json(event).encode(), hashlib.sha256).hexdigest()
        self.db.execute(
            "INSERT INTO audit(sequence,event,previous_hash,event_hash) VALUES(?,?,?,?)",
            (sequence, _json(event), previous, digest),
        )

    def verify_audit_chain(self) -> bool:
        with self._lock:
            previous = "0" * 64
            rows = self.db.execute(
                "SELECT sequence,event,previous_hash,event_hash FROM audit ORDER BY sequence"
            ).fetchall()
            for expected_sequence, (sequence, raw, stored_previous, digest) in enumerate(rows, 1):
                try:
                    event = json.loads(raw)
                except (TypeError, ValueError):
                    return False
                if not isinstance(event, dict):
                    return False
                expected = hmac.new(self._audit_key, _json(event).encode(), hashlib.sha256).hexdigest()
                if (sequence != expected_sequence or event.get("sequence") != sequence
                    or stored_previous != previous or event.get("previous_hash") != previous
                    or not hmac.compare_digest(expected, digest)):
                    return False
                previous = digest
            return True

    def _store_grant(self, grant: Grant) -> None:
        self.db.execute(
            "INSERT INTO grants(grant_id,payload,signature) VALUES(?,?,?)",
            (grant.grant_id, _json(grant.payload()), grant.signature),
        )
        self.db.execute("INSERT INTO budgets(grant_id,consumed) VALUES(?,0)", (grant.grant_id,))

    def issue_root_grant(
        self, *, authenticated_authority_id: str, authority_credential: bytes, agent_id: str,
        principal_id: str, task_id: str, actions: set[str], resources: set[str],
        budget_limit: int, not_before: datetime, expires_at: datetime,
    ) -> Grant:
        now = self._clock()
        with self._lock:
            if (authenticated_authority_id not in self._authorities
                or not self._authority_verifier(authenticated_authority_id, authority_credential)):
                self._audit("root_grant_denied", {"authority": authenticated_authority_id})
                raise Denied("caller is not an authenticated root authority")
            if not all((agent_id, principal_id, task_id)) or not actions or not resources:
                raise ValueError("root grant identity and scopes must be non-empty")
            if budget_limit < 0 or not_before.tzinfo is None or expires_at.tzinfo is None:
                raise ValueError("invalid budget or grant timestamps")
            if not_before < now or expires_at <= not_before:
                raise Denied("invalid root grant validity window")
            grant = Grant(
                secrets.token_urlsafe(24), agent_id, principal_id, task_id, None, None,
                frozenset(actions), frozenset(resources), budget_limit, now,
                not_before, expires_at, self.policy_version,
            )
            grant = Grant(**{**asdict(grant), "signature": self.signer.sign(grant.payload())})
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self._store_grant(grant)
                self._audit("root_grant_issued", {
                    "grant_id": grant.grant_id, "agent_id": agent_id,
                    "task_id": task_id, "authority": authenticated_authority_id,
                })
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            return grant

    def _load(self, grant_id: str) -> Grant:
        row = self.db.execute(
            "SELECT payload,signature FROM grants WHERE grant_id=?", (grant_id,)
        ).fetchone()
        if row is None:
            raise Denied("unknown grant")
        return Grant.from_payload(json.loads(row[0]), row[1])

    def _valid(self, grant_id: str, now: datetime) -> tuple[Grant, list[Grant]]:
        chain: list[Grant] = []
        current_id: str | None = grant_id
        seen: set[str] = set()
        while current_id:
            if current_id in seen:
                raise Denied("delegation ancestry contains a cycle")
            seen.add(current_id)
            if self.db.execute("SELECT 1 FROM revoked WHERE grant_id=?", (current_id,)).fetchone():
                raise Denied("grant or ancestor has been revoked")
            current = self._load(current_id)
            if not self.signer.verify(current.payload(), current.signature):
                raise Denied("grant signature is invalid")
            if current.policy_version != self.policy_version:
                raise Denied("grant policy version is stale")
            if now.tzinfo is None or now < current.not_before or now >= current.expires_at:
                raise Denied("grant is outside its validity window")
            chain.append(current)
            current_id = current.parent_grant_id
        leaf = chain[0]
        for child, parent in zip(chain, chain[1:]):
            if (child.parent_task_id != parent.task_id
                or child.principal_id != parent.principal_id
                or child.expires_at > parent.expires_at
                or not child.actions.issubset(parent.actions)
                or not child.resources.issubset(parent.resources)
                or child.budget_limit > parent.budget_limit):
                raise Denied("delegation chain violates parent constraints")
        if chain[-1].parent_task_id is not None:
            raise Denied("root grant contains a parent task")
        return leaf, chain

    def delegate(
        self, *, authenticated_agent_id: str, parent_grant_id: str,
        child_agent_id: str, child_task_id: str, actions: set[str],
        resources: set[str], budget_limit: int,
        not_before: datetime, expires_at: datetime,
    ) -> Grant:
        now = self._clock()
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                parent, _ = self._valid(parent_grant_id, now)
                if authenticated_agent_id != parent.agent_id:
                    raise Denied("caller is not the authenticated parent grant holder")
                if "delegate" not in parent.actions:
                    raise Denied("parent grant does not permit delegation")
                if not actions or not resources or not actions.issubset(parent.actions):
                    raise Denied("child actions exceed parent authority")
                if not resources.issubset(parent.resources):
                    raise Denied("child resources exceed parent authority")
                if budget_limit < 0 or budget_limit > parent.budget_limit:
                    raise Denied("child budget exceeds parent budget ceiling")
                if (not_before.tzinfo is None or expires_at.tzinfo is None
                    or not_before < max(now, parent.not_before)
                    or expires_at > parent.expires_at or expires_at <= not_before):
                    raise Denied("child temporal window exceeds parent validity")
                if not child_agent_id or not child_task_id or child_task_id == parent.task_id:
                    raise Denied("invalid child identity or task")
                child = Grant(
                    secrets.token_urlsafe(24), child_agent_id, parent.principal_id,
                    child_task_id, parent.task_id, parent.grant_id,
                    frozenset(actions), frozenset(resources), budget_limit,
                    now, not_before, expires_at, self.policy_version,
                )
                child = Grant(**{**asdict(child), "signature": self.signer.sign(child.payload())})
                self._store_grant(child)
                self._audit("delegation_issued", {
                    "parent_grant_id": parent.grant_id, "child_grant_id": child.grant_id,
                    "task_id": child_task_id, "budget_limit": budget_limit,
                })
                self.db.execute("COMMIT")
                return child
            except Exception as exc:
                self.db.execute("ROLLBACK")
                self._record_failure("delegation_denied", exc, {"parent_grant_id": parent_grant_id})
                raise

    def _record_failure(self, event_type: str, exc: Exception, details: dict) -> None:
        try:
            self.db.execute("BEGIN IMMEDIATE")
            self._audit(event_type, {**details, "error": type(exc).__name__, "message": str(exc)})
            self.db.execute("COMMIT")
        except Exception:
            try:
                self.db.execute("ROLLBACK")
            except sqlite3.Error:
                pass

    def now(self) -> datetime:
        """Return the kernel's trusted time so enforcement layers share one clock."""
        return self._clock()

    def authorize(
        self, request: AuthorizationRequest, *, authenticated_agent_id: str,
        budget_cost: int = 1,
    ) -> Grant:
        """Authorize one request. ``budget_cost`` is chosen by the host, never the agent."""
        if not isinstance(budget_cost, int) or isinstance(budget_cost, bool) or budget_cost <= 0:
            raise ValueError("budget_cost must be a positive integer")
        return self._authorize(request, authenticated_agent_id=authenticated_agent_id,
                               budget_cost=budget_cost)

    def grant_lineage(self, grant_id: str) -> tuple[Grant, ...]:
        """Return the fully validated ancestry of a grant, leaf first, root last.

        Raises Denied if any grant in the chain is unknown, revoked, expired,
        mis-signed, cyclic, or violates attenuation.
        """
        with self._lock:
            _, chain = self._valid(grant_id, self._clock())
            return tuple(chain)

    def record_enforcement_event(self, event_type: str, details: Mapping[str, object]) -> None:
        """Append an execution-plane event to the audit chain.

        Restricted to ``enforcement_*`` event types that carry a request id, so
        execution-plane code cannot write kernel-owned event types. Raises if the
        event cannot be committed; callers must treat that as a failed control.
        """
        if not isinstance(event_type, str) or not event_type.startswith("enforcement_"):
            raise ValueError("enforcement events must use an 'enforcement_' event type")
        request_id = details.get("request_id")
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("enforcement events must carry a request_id")
        self._record_success(event_type, dict(details))

    def _authorize(
        self, request: AuthorizationRequest, *, authenticated_agent_id: str, budget_cost: int,
    ) -> Grant:
        now = self._clock()
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                if not request.request_id or not request.nonce:
                    raise Denied("request id and nonce are required")
                if self.db.execute("SELECT 1 FROM nonces WHERE nonce=?", (request.nonce,)).fetchone():
                    raise ReplayDetected("nonce has already been consumed")
                if request.requested_at.tzinfo is None or abs(
                    (now - request.requested_at).total_seconds()
                ) > self.max_request_age_seconds:
                    raise Denied("request is stale or outside clock-skew policy")
                grant, chain = self._valid(request.grant_id, now)
                if authenticated_agent_id != grant.agent_id or request.agent_id != authenticated_agent_id:
                    raise Denied("authenticated identity does not match grant holder")
                if request.task_id != grant.task_id:
                    raise Denied("task does not match grant")
                if request.action not in grant.actions or request.resource not in grant.resources:
                    raise Denied("action or resource is outside grant scope")
                if request.policy_version != self.policy_version:
                    raise Denied("request policy version mismatch")
                self.db.execute(
                    "INSERT INTO nonces(nonce,request_id,consumed_at) VALUES(?,?,?)",
                    (request.nonce, request.request_id, _time(now)),
                )
                for ancestor in chain:
                    row = self.db.execute(
                        "SELECT consumed FROM budgets WHERE grant_id=?", (ancestor.grant_id,)
                    ).fetchone()
                    if row is None or row[0] + budget_cost > ancestor.budget_limit:
                        raise Denied("shared ancestor budget exhausted")
                    self.db.execute(
                        "UPDATE budgets SET consumed=consumed+? WHERE grant_id=?",
                        (budget_cost, ancestor.grant_id),
                    )
                self._audit("authorization_allowed", {
                    "request_id": request.request_id, "grant_id": grant.grant_id,
                    "agent_id": authenticated_agent_id, "task_id": request.task_id,
                    "action": request.action, "resource": request.resource,
                })
                self.db.execute("COMMIT")
                return grant
            except Exception as exc:
                self.db.execute("ROLLBACK")
                self._record_failure(
                    "authorization_denied", exc,
                    {"request_id": request.request_id, "grant_id": request.grant_id,
                     "agent_id": authenticated_agent_id, "action": request.action,
                     "resource": request.resource},
                )
                raise

    def execute(
        self, request: AuthorizationRequest, *,
        authenticated_agent_id: str, parameters: Mapping[str, object] | None = None,
    ) -> object:
        """Execute only a host-registered handler bound to the exact authorized request."""
        parameters = dict(parameters or {})
        with self._lock:
            if parameters_digest(parameters) != request.parameters_hash:
                self._record_failure("execution_binding_denied", Denied("parameter digest mismatch"),
                                     {"request_id": request.request_id})
                raise Denied("execution parameters differ from the authorized request")
            registered = self._executors.get((request.action, request.resource))
            if registered is None:
                self._record_failure("execution_target_denied", Denied("no registered executor"),
                                     {"request_id": request.request_id})
                raise Denied("no host-registered executor for this action and resource")
            handler, budget_cost = registered
            self._authorize(request, authenticated_agent_id=authenticated_agent_id,
                            budget_cost=budget_cost)
            try:
                result = handler(parameters)
                self._record_success("execution_succeeded", {"request_id": request.request_id})
                return result
            except Exception as exc:
                self._record_failure("execution_failed", exc, {"request_id": request.request_id})
                raise

    def _record_success(self, event_type: str, details: dict) -> None:
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self._audit(event_type, details)
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise

    def revoke(self, grant_id: str, *, authenticated_authority_id: str,
               authority_credential: bytes) -> set[str]:
        with self._lock:
            if (authenticated_authority_id not in self._authorities
                or not self._authority_verifier(authenticated_authority_id, authority_credential)):
                self._record_failure("revocation_denied", Denied("unauthorized authority"),
                                     {"authority": authenticated_authority_id, "grant_id": grant_id})
                raise Denied("caller is not an authenticated revocation authority")
            self.db.execute("BEGIN IMMEDIATE")
            try:
                if not self.db.execute("SELECT 1 FROM grants WHERE grant_id=?", (grant_id,)).fetchone():
                    raise Denied("unknown grant")
                descendants = {grant_id}
                frontier = [grant_id]
                while frontier:
                    parent_id = frontier.pop()
                    rows = self.db.execute("SELECT grant_id,payload FROM grants").fetchall()
                    for child_id, raw_payload in rows:
                        if json.loads(raw_payload).get("parent_grant_id") != parent_id:
                            continue
                        if child_id not in descendants:
                            descendants.add(child_id)
                            frontier.append(child_id)
                self.db.executemany(
                    "INSERT OR IGNORE INTO revoked(grant_id) VALUES(?)",
                    [(item,) for item in descendants],
                )
                self._audit("grant_revoked", {
                    "grant_id": grant_id, "revoked_grant_ids": sorted(descendants),
                    "authority": authenticated_authority_id,
                })
                self.db.execute("COMMIT")
                return descendants
            except Exception as exc:
                self.db.execute("ROLLBACK")
                self._record_failure("revocation_failed", exc, {"grant_id": grant_id})
                raise

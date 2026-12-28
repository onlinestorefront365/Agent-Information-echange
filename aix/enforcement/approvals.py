"""Approval tickets and the AIX-authorized approval decision.

Adapted from Quik ``approvals.py`` / ``redis_approvals.py`` (payload-bound,
single-use, TTL-bound tickets). Changes:
- Deciding is a protected AIX operation. The reviewer must hold the
  ``approval.decide`` action on ``approvals:<tool>`` through a valid grant, and the
  decision request is bound to the exact ticket and verdict.
- Reviewer independence is lineage-based: the reviewer's and requester's grant
  chains must share no agent. A requester cannot approve itself, confer reviewer
  power on a delegate, or share an orchestrating ancestor with its reviewer.
- A decision is one atomic compare-and-set from pending; the loser gets a conflict.
- Ticket expiry uses the kernel clock. Quik's webhook (shared HMAC secret, reviewer
  id taken from the body) is not imported; a transport must authenticate the
  reviewer and pass that identity here.
The store is in-memory and single-process; a distributed store must preserve the
same atomic decide and consume semantics (Quik's Redis Lua script is the model).
"""
from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
from typing import TYPE_CHECKING

from aix.core import AIX, AuthorizationRequest, Denied, parameters_digest

if TYPE_CHECKING:
    from .context import ExecutionContext

APPROVAL_ACTION = "approval.decide"


class ApprovalError(Exception):
    """Base class for approval errors."""


class ApprovalConflict(ApprovalError):
    """The ticket is not pending (already decided, consumed, or expired)."""


class TicketStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CONSUMED = "consumed"
    EXPIRED = "expired"


@dataclass(frozen=True)
class Ticket:
    ticket_id: str
    payload_hash: str
    requester_grant_id: str
    requester_agent_id: str
    tenant_id: str
    tool_name: str
    created_at: datetime
    expires_at: datetime
    status: TicketStatus = TicketStatus.PENDING
    reviewer_agent_id: str | None = None
    reviewer_grant_id: str | None = None


def compute_payload_hash(ctx: "ExecutionContext", tool_name: str, args: object) -> str:
    """Bind an approval to the exact grant, agent, tenant, tool, and arguments."""
    canonical = json.dumps(
        {"grant_id": ctx.grant_id, "agent_id": ctx.agent_id, "principal_id": ctx.principal_id,
         "tenant_id": ctx.tenant_id, "task_id": ctx.task_id, "tool": tool_name,
         "args": args.model_dump(mode="json")},  # type: ignore[attr-defined]
        sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class InMemoryApprovalStore:
    """Thread-safe, single-process store with atomic decide and consume."""

    def __init__(self, *, ttl_seconds: int = 900) -> None:
        if not isinstance(ttl_seconds, int) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be a positive integer")
        self._ttl = timedelta(seconds=ttl_seconds)
        self._lock = threading.Lock()
        self._tickets: dict[str, Ticket] = {}
        self._by_hash: dict[str, str] = {}

    @staticmethod
    def _effective(ticket: Ticket, now: datetime) -> Ticket:
        if ticket.status in (TicketStatus.PENDING, TicketStatus.APPROVED) and now >= ticket.expires_at:
            return replace(ticket, status=TicketStatus.EXPIRED)
        return ticket

    def create_or_get_pending(
        self, *, payload_hash: str, requester_grant_id: str, requester_agent_id: str,
        tenant_id: str, tool_name: str, now: datetime,
    ) -> Ticket:
        with self._lock:
            existing_id = self._by_hash.get(payload_hash)
            if existing_id:
                existing = self._effective(self._tickets[existing_id], now)
                if existing.status in (TicketStatus.PENDING, TicketStatus.APPROVED,
                                       TicketStatus.REJECTED):
                    return existing
            ticket = Ticket(
                ticket_id="apr_" + uuid.uuid4().hex[:16], payload_hash=payload_hash,
                requester_grant_id=requester_grant_id, requester_agent_id=requester_agent_id,
                tenant_id=tenant_id, tool_name=tool_name, created_at=now,
                expires_at=now + self._ttl)
            self._tickets[ticket.ticket_id] = ticket
            self._by_hash[payload_hash] = ticket.ticket_id
            return ticket

    def get(self, ticket_id: str, now: datetime) -> Ticket | None:
        with self._lock:
            ticket = self._tickets.get(ticket_id)
            return self._effective(ticket, now) if ticket else None

    def decide(
        self, ticket_id: str, *, approved: bool, reviewer_agent_id: str,
        reviewer_grant_id: str, now: datetime,
    ) -> Ticket:
        """Atomically move a pending ticket to approved or rejected, exactly once."""
        with self._lock:
            ticket = self._tickets.get(ticket_id)
            if ticket is None:
                raise ApprovalError("unknown approval ticket")
            current = self._effective(ticket, now)
            if current.status is not TicketStatus.PENDING:
                raise ApprovalConflict(f"ticket is already {current.status.value}")
            decided = replace(
                ticket, status=TicketStatus.APPROVED if approved else TicketStatus.REJECTED,
                reviewer_agent_id=reviewer_agent_id, reviewer_grant_id=reviewer_grant_id)
            self._tickets[ticket_id] = decided
            return decided

    def consume_if_approved(self, payload_hash: str, now: datetime) -> bool:
        """Atomically consume an approved, unexpired ticket. Single use."""
        with self._lock:
            ticket_id = self._by_hash.get(payload_hash)
            if ticket_id is None:
                return False
            ticket = self._tickets[ticket_id]
            if self._effective(ticket, now).status is not TicketStatus.APPROVED:
                return False
            self._tickets[ticket_id] = replace(ticket, status=TicketStatus.CONSUMED)
            del self._by_hash[payload_hash]
            return True


class ApprovalService:
    """Approval decisions as an AIX-authorized, independence-checked operation."""

    def __init__(self, aix: AIX, store: InMemoryApprovalStore) -> None:
        if not isinstance(aix, AIX):
            raise TypeError("an AIX kernel instance is required")
        self._aix = aix
        self.store = store

    @staticmethod
    def resource_for(tool_name: str) -> str:
        return f"approvals:{tool_name}"

    @staticmethod
    def decision_parameters_hash(ticket_id: str, approved: bool) -> str:
        return parameters_digest({"ticket_id": ticket_id, "approved": approved})

    def _event(self, event_type: str, request_id: str, **details: object) -> None:
        self._aix.record_enforcement_event(event_type, {"request_id": request_id, **details})

    def decide(
        self, ticket_id: str, *, approved: bool, request: AuthorizationRequest,
        authenticated_reviewer_id: str,
    ) -> Ticket:
        """Record a verdict. Raises Denied or ApprovalError; never partially applies."""
        now = self._aix.now()
        ticket = self.store.get(ticket_id, now)
        if ticket is None:
            raise Denied("unknown approval ticket")
        try:
            if ticket.status is not TicketStatus.PENDING:
                raise ApprovalConflict(f"ticket is already {ticket.status.value}")
            if (request.action != APPROVAL_ACTION
                    or request.resource != self.resource_for(ticket.tool_name)):
                raise Denied("decision request does not target this approval")
            if request.parameters_hash != self.decision_parameters_hash(ticket_id, approved):
                raise Denied("decision request is not bound to this ticket and verdict")
            reviewer_grant = self._aix.authorize(
                request, authenticated_agent_id=authenticated_reviewer_id)
            self._require_independent(ticket, reviewer_grant.grant_id)
            self._event("enforcement_approval_decision_attempt", request.request_id,
                        ticket_id=ticket_id, reviewer_grant_id=reviewer_grant.grant_id,
                        approved=approved)
            decided = self.store.decide(
                ticket_id, approved=approved, reviewer_agent_id=reviewer_grant.agent_id,
                reviewer_grant_id=reviewer_grant.grant_id, now=self._aix.now())
        except (Denied, ApprovalError) as exc:
            try:
                self._event("enforcement_approval_denied", request.request_id,
                            ticket_id=ticket_id, reason=str(exc))
            except Exception:
                pass
            raise
        try:
            self._event("enforcement_approval_decided", request.request_id,
                        ticket_id=ticket_id, status=decided.status.value,
                        reviewer_grant_id=decided.reviewer_grant_id)
        except Exception:
            pass
        return decided

    def _require_independent(self, ticket: Ticket, reviewer_grant_id: str) -> None:
        reviewer_chain = self._aix.grant_lineage(reviewer_grant_id)
        requester_chain = self._aix.grant_lineage(ticket.requester_grant_id)
        reviewer_agents = {g.agent_id for g in reviewer_chain}
        requester_agents = {g.agent_id for g in requester_chain} | {ticket.requester_agent_id}
        if reviewer_agents & requester_agents:
            raise Denied("reviewer is not independent of the requester's delegation lineage")

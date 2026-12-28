"""Fixed, fail-closed enforcement pipeline under AIX authority.

Adapted from Quik ``dispatcher.py`` and ``middleware.py`` (schema validation, ABAC
ownership, risk gate). Deliberately different from Quik:
- There is no caller-supplied middleware list. The stage order is fixed here, so an
  empty or reordered pipeline cannot be configured.
- Quik's RBAC middleware (ambient roles) and in-memory budget/audit middleware are
  replaced by the AIX kernel: the grant and delegation lineage are verified by
  ``AIX.authorize``, budget is charged to every ancestor grant, and audit events go
  to the kernel's tamper-evident chain.
- The handler runs only if every required stage recorded completion, so a stage that
  is removed, replaced with a no-op, or reordered denies instead of executing.
- Ambiguity denies: unknown tool, action/resource mismatch, parameter mismatch,
  guard or risk-function errors, missing approval service for gated risk, and an
  audit failure before execution.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum
from typing import Any, Awaitable, Callable

from pydantic import ValidationError

from aix.core import AIX, AuthorizationRequest, Denied, Grant, parameters_digest

from .approvals import ApprovalService, TicketStatus, compute_payload_hash
from .context import ExecutionContext
from .registry import OWNERSHIP_NOT_APPLICABLE, RiskTier, ToolRegistry, ToolSpec

REQUIRED_STAGES = ("binding", "authorization", "schema", "ownership", "risk", "execute")


class PipelineStatus(str, Enum):
    ALLOWED = "allowed"
    DENIED = "denied"
    PENDING_APPROVAL = "pending_approval"
    ERROR = "error"


@dataclass(frozen=True)
class PipelineResult:
    request_id: str
    status: PipelineStatus
    output: Any = None
    error: str | None = None
    approval_ticket_id: str | None = None
    audit_complete: bool = True


class _Run:
    def __init__(self, request: AuthorizationRequest, agent_id: str, tool_name: str,
                 raw_args: Any) -> None:
        self.request = request
        self.agent_id = agent_id
        self.tool_name = tool_name
        self.raw_args = raw_args
        self.spec: ToolSpec | None = None
        self.grant: Grant | None = None
        self.ctx: ExecutionContext | None = None
        self.parsed: Any = None
        self.risk: RiskTier | None = None
        self.completed: list[str] = []


class GuardedPipeline:
    def __init__(
        self, *, aix: AIX, registry: ToolRegistry,
        db_factory: Callable[[], Any],
        tenant_resolver: Callable[[Grant], str],
        approvals: ApprovalService | None = None,
        gate_threshold: RiskTier = RiskTier.HIGH,
    ) -> None:
        if not isinstance(aix, AIX):
            raise TypeError("an AIX kernel instance is required")
        if not isinstance(registry, ToolRegistry):
            raise TypeError("a ToolRegistry is required")
        if not callable(db_factory) or not callable(tenant_resolver):
            raise ValueError("db_factory and tenant_resolver must be callable")
        if approvals is not None and not isinstance(approvals, ApprovalService):
            raise TypeError("approvals must be an ApprovalService")
        if not isinstance(gate_threshold, RiskTier):
            raise ValueError("gate_threshold must be a RiskTier")
        self._aix = aix
        self._registry = registry
        self._db_factory = db_factory
        self._tenant_resolver = tenant_resolver
        self._approvals = approvals
        self._gate_threshold = gate_threshold
        registry.freeze()
        self._stages: tuple[Callable[[_Run], Awaitable[PipelineResult | None]], ...] = (
            self._stage_binding, self._stage_authorization, self._stage_schema,
            self._stage_ownership, self._stage_risk,
        )

    # ------------------------------------------------------------------ entry

    async def dispatch(
        self, request: AuthorizationRequest, *, authenticated_agent_id: str,
        tool_name: str, raw_args: dict[str, Any],
    ) -> PipelineResult:
        run = _Run(request, authenticated_agent_id, tool_name, raw_args)
        try:
            for stage in self._stages:
                result = await stage(run)
                if result is not None:
                    return result
            return await self._run_handler(run)
        except Exception as exc:  # fail closed on any unexpected enforcement error
            return self._deny(run, "internal", "internal enforcement error",
                              error_type=type(exc).__name__)

    # ----------------------------------------------------------------- helpers

    def _audit(self, run: _Run, event_type: str, **details: object) -> bool:
        try:
            self._aix.record_enforcement_event(event_type, {
                "request_id": run.request.request_id, "tool": run.tool_name,
                "agent_id": run.agent_id, "grant_id": run.request.grant_id,
                "parameters_hash": run.request.parameters_hash, **details})
            return True
        except Exception:
            return False

    def _deny(self, run: _Run, stage: str, reason: str, *,
              status: PipelineStatus = PipelineStatus.DENIED, **details: object) -> PipelineResult:
        audited = self._audit(run, "enforcement_denied", stage=stage, reason=reason, **details)
        return PipelineResult(run.request.request_id, status, error=reason, audit_complete=audited)

    # ------------------------------------------------------------------ stages

    async def _stage_binding(self, run: _Run) -> PipelineResult | None:
        spec = self._registry._get(run.tool_name)
        if spec is None:
            return self._deny(run, "binding", "unknown tool")
        if (run.request.action, run.request.resource) != (spec.action, spec.resource):
            return self._deny(run, "binding", "request action or resource does not match the tool")
        if not isinstance(run.raw_args, dict):
            return self._deny(run, "binding", "arguments must be an object")
        try:
            digest = parameters_digest(run.raw_args)
        except (TypeError, ValueError):
            return self._deny(run, "binding", "arguments are not canonicalizable")
        if digest != run.request.parameters_hash:
            return self._deny(run, "binding", "arguments differ from the authorized request")
        run.spec = spec
        run.completed.append("binding")
        return None

    async def _stage_authorization(self, run: _Run) -> PipelineResult | None:
        assert run.spec is not None
        try:
            grant = self._aix.authorize(
                run.request, authenticated_agent_id=run.agent_id,
                budget_cost=run.spec.budget_cost)
        except Denied as exc:
            return self._deny(run, "authorization", str(exc))
        tenant = self._tenant_resolver(grant)
        run.grant = grant
        run.ctx = ExecutionContext.from_grant(
            grant, request_id=run.request.request_id, tenant_id=tenant)
        run.completed.append("authorization")
        return None

    async def _stage_schema(self, run: _Run) -> PipelineResult | None:
        assert run.spec is not None
        try:
            run.parsed = run.spec.input_model.model_validate(run.raw_args)
        except ValidationError:
            return self._deny(run, "schema", "argument validation failed",
                              status=PipelineStatus.ERROR)
        run.completed.append("schema")
        return None

    async def _stage_ownership(self, run: _Run) -> PipelineResult | None:
        assert run.spec is not None and run.ctx is not None
        guard = run.spec.ownership
        if guard is not OWNERSHIP_NOT_APPLICABLE:
            try:
                allowed = await guard(run.parsed, run.ctx, self._db_factory())  # type: ignore[operator]
            except Exception:
                return self._deny(run, "ownership", "ownership check failed")
            if allowed is not True:
                return self._deny(run, "ownership",
                                  "resource not found or access denied under current tenant scope")
        run.completed.append("ownership")
        return None

    async def _stage_risk(self, run: _Run) -> PipelineResult | None:
        assert run.spec is not None and run.ctx is not None
        risk = run.spec.base_risk
        if run.spec.dynamic_risk is not None:
            try:
                risk = max(risk, run.spec.dynamic_risk(run.parsed, run.ctx))
            except Exception:
                risk = RiskTier.CRITICAL  # an unevaluable risk function is treated as maximal
        run.risk = risk
        if risk >= self._gate_threshold:
            if self._approvals is None:
                return self._deny(run, "risk", "approval required but no approval service is configured",
                                  risk=risk.name)
            store = self._approvals.store
            now = self._aix.now()
            payload_hash = compute_payload_hash(run.ctx, run.spec.name, run.parsed)
            if not store.consume_if_approved(payload_hash, now):
                ticket = store.create_or_get_pending(
                    payload_hash=payload_hash, requester_grant_id=run.ctx.grant_id,
                    requester_agent_id=run.ctx.agent_id, tenant_id=run.ctx.tenant_id,
                    tool_name=run.spec.name, now=now)
                if ticket.status is TicketStatus.REJECTED:
                    return self._deny(run, "risk", "approval was rejected",
                                      risk=risk.name, ticket_id=ticket.ticket_id)
                audited = self._audit(run, "enforcement_pending_approval",
                                      ticket_id=ticket.ticket_id, risk=risk.name)
                return PipelineResult(
                    run.request.request_id, PipelineStatus.PENDING_APPROVAL,
                    error=f"human approval required (ticket={ticket.ticket_id}, risk={risk.name})",
                    approval_ticket_id=ticket.ticket_id, audit_complete=audited)
        run.completed.append("risk")
        return None

    # ---------------------------------------------------------------- terminal

    async def _run_handler(self, run: _Run) -> PipelineResult:
        if run.completed != list(REQUIRED_STAGES[:-1]) or run.spec is None or run.ctx is None:
            return self._deny(run, "integrity",
                              "required enforcement stages did not all complete",
                              completed=",".join(run.completed))
        if not self._audit(run, "enforcement_execution_started",
                           risk=run.risk.name if run.risk else None):
            return PipelineResult(run.request.request_id, PipelineStatus.DENIED,
                                  error="audit unavailable; execution blocked",
                                  audit_complete=False)
        run.completed.append("execute")
        try:
            output = await asyncio.wait_for(
                run.spec.handler(run.parsed, run.ctx), timeout=run.spec.timeout_seconds)
        except asyncio.TimeoutError:
            ok = self._audit(run, "enforcement_execution_failed", reason="timeout")
            return PipelineResult(run.request.request_id, PipelineStatus.ERROR,
                                  error=f"tool timed out after {run.spec.timeout_seconds}s",
                                  audit_complete=ok)
        except Exception as exc:
            ok = self._audit(run, "enforcement_execution_failed", reason=type(exc).__name__)
            return PipelineResult(run.request.request_id, PipelineStatus.ERROR,
                                  error="tool execution failed", audit_complete=ok)
        ok = self._audit(run, "enforcement_executed")
        return PipelineResult(run.request.request_id, PipelineStatus.ALLOWED,
                              output=output, audit_complete=ok)

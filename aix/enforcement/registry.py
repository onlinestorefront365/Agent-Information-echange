"""Tool registry with fail-closed registration rules.

Adapted from Quik ``agent_tool_middleware/registry.py``. Changes:
- ``required_permission`` (a role permission) is replaced by the AIX ``action`` and
  ``resource`` the tool requires; the pipeline requires the request's authorized
  action and resource to match them exactly.
- Ownership policy must be declared explicitly: a guard, or
  ``OWNERSHIP_NOT_APPLICABLE``. Quik silently skipped tools with no guard.
- ``base_risk`` has no default (Quik defaulted to LOW).
- Input models must forbid extra fields; this is verified, not assumed.
- The registry is frozen when a pipeline adopts it.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Awaitable, Callable

from pydantic import BaseModel

from .context import ExecutionContext


class RiskTier(IntEnum):
    LOW = 1       # Read-only, idempotent lookups
    MEDIUM = 2    # Reversible state mutations within normal thresholds
    HIGH = 3      # Financial transfers, external messages, bulk writes
    CRITICAL = 4  # Destructive actions, privilege changes, schema changes


class _NotApplicable:
    def __repr__(self) -> str:
        return "OWNERSHIP_NOT_APPLICABLE"


OWNERSHIP_NOT_APPLICABLE = _NotApplicable()

ToolHandler = Callable[[Any, ExecutionContext], Awaitable[Any]]
OwnershipGuard = Callable[[Any, ExecutionContext, Any], Awaitable[bool]]
DynamicRiskFn = Callable[[Any, ExecutionContext], RiskTier]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    action: str
    resource: str
    input_model: type[BaseModel]
    base_risk: RiskTier
    ownership: OwnershipGuard | _NotApplicable
    handler: ToolHandler
    dynamic_risk: DynamicRiskFn | None
    timeout_seconds: float
    budget_cost: int


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._frozen = False

    def register(
        self, *, name: str, action: str, resource: str, input_model: type[BaseModel],
        base_risk: RiskTier, ownership: OwnershipGuard | _NotApplicable,
        dynamic_risk: DynamicRiskFn | None = None,
        timeout_seconds: float = 10.0, budget_cost: int = 1,
    ) -> Callable[[ToolHandler], ToolHandler]:
        if self._frozen:
            raise RuntimeError("tool registry is frozen; tools cannot change after the pipeline starts")
        if not all(isinstance(v, str) and v for v in (name, action, resource)):
            raise ValueError("name, action, and resource must be non-empty strings")
        if name in self._tools:
            raise ValueError(f"tool already registered: {name}")
        if not (isinstance(input_model, type) and issubclass(input_model, BaseModel)):
            raise ValueError("input_model must be a pydantic BaseModel subclass")
        if input_model.model_config.get("extra") != "forbid":
            raise ValueError("input_model must set extra='forbid' so injected fields are rejected")
        if not isinstance(base_risk, RiskTier):
            raise ValueError("base_risk must be a RiskTier")
        if not (ownership is OWNERSHIP_NOT_APPLICABLE or callable(ownership)):
            raise ValueError("ownership must be a guard or OWNERSHIP_NOT_APPLICABLE")
        if not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if not isinstance(budget_cost, int) or isinstance(budget_cost, bool) or budget_cost <= 0:
            raise ValueError("budget_cost must be a positive integer")

        def decorator(func: ToolHandler) -> ToolHandler:
            if not callable(func):
                raise ValueError("handler must be callable")
            self._tools[name] = ToolSpec(
                name=name, action=action, resource=resource, input_model=input_model,
                base_risk=base_risk, ownership=ownership, handler=func,
                dynamic_risk=dynamic_risk, timeout_seconds=float(timeout_seconds),
                budget_cost=budget_cost,
            )
            return func

        return decorator

    def freeze(self) -> None:
        self._frozen = True

    def _get(self, name: object) -> ToolSpec | None:
        return self._tools.get(name) if isinstance(name, str) else None

    def names(self) -> frozenset[str]:
        return frozenset(self._tools)

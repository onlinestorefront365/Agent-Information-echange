"""AIX execution-plane enforcement layer (adapted from Quik agent-tool-middleware).

AIX grants and delegation lineage are the only source of authority. This package
validates, ownership-checks, risk-gates, and audits operations that AIX has already
authorized. It requires pydantic (``pip install aix-zero-trust[enforcement]``); the
reference kernel itself remains dependency-free. See PROVENANCE.md for the origin of
each adapted module and the Quik components that were deliberately not imported.
"""
from .approvals import (
    APPROVAL_ACTION, ApprovalConflict, ApprovalError, ApprovalService,
    InMemoryApprovalStore, Ticket, TicketStatus,
)
from .context import ExecutionContext
from .pipeline import GuardedPipeline, PipelineResult, PipelineStatus, REQUIRED_STAGES
from .registry import OWNERSHIP_NOT_APPLICABLE, RiskTier, ToolRegistry, ToolSpec

__all__ = [
    "APPROVAL_ACTION", "ApprovalConflict", "ApprovalError", "ApprovalService",
    "ExecutionContext", "GuardedPipeline", "InMemoryApprovalStore",
    "OWNERSHIP_NOT_APPLICABLE", "PipelineResult", "PipelineStatus",
    "REQUIRED_STAGES", "RiskTier", "Ticket", "TicketStatus", "ToolRegistry", "ToolSpec",
]

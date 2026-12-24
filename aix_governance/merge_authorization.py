"""Fail-closed merge authorization policy prototype for AIX.

This module evaluates policy only. It does not authenticate callers, persist grants,
verify cryptographic signatures, or execute GitHub merges. Those controls must be
provided by the runtime before this evaluator can authorize production operations.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import FrozenSet, Iterable, Optional

MERGE_ACTION = "repository.pull_request.merge"


@dataclass(frozen=True)
class Grant:
    grant_id: str
    issuer: str
    subject: str
    task_id: str
    parent_grant_id: Optional[str]
    actions: FrozenSet[str]
    repositories: FrozenSet[str]
    base_branches: FrozenSet[str]
    not_before: datetime
    expires_at: datetime
    revoked: bool = False


@dataclass(frozen=True)
class MergeEvidence:
    repository: str
    pull_request: int
    base_branch: str
    head_sha: str
    task_chain: tuple[str, ...]
    executor: str
    author: str
    verifier: str
    verifier_approved_sha: str
    test_evidence_sha: str
    tests_passed: bool
    required_reviews_satisfied: bool
    blocking_threads_remaining: bool
    merge_conflicts: bool
    pr_open: bool
    pr_is_draft: bool


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    grant_id: Optional[str] = None
    head_sha: Optional[str] = None


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def _deny(reason: str) -> Decision:
    return Decision(False, reason)


def _is_subset(child: Grant, parent: Grant) -> bool:
    return (
        child.actions <= parent.actions
        and child.repositories <= parent.repositories
        and child.base_branches <= parent.base_branches
        and _utc(child.not_before) >= _utc(parent.not_before)
        and _utc(child.expires_at) <= _utc(parent.expires_at)
    )


def authorize_merge(
    *,
    root_grant: Grant,
    executor_grant: Grant,
    delegation_chain: Iterable[Grant],
    evidence: MergeEvidence,
    now: datetime,
) -> Decision:
    """Evaluate one exact merge against the owner-to-AIX root delegation.

    delegation_chain is ordered from the root's child toward the executor's
    grant. For an AIX-executed merge it may be empty, because AIX retains its
    root authority. This function returns a decision only; it performs no merge.
    """
    try:
        current = _utc(now)
        grants = list(delegation_chain)
        _utc(root_grant.not_before)
        _utc(root_grant.expires_at)
        _utc(executor_grant.not_before)
        _utc(executor_grant.expires_at)
    except (ValueError, TypeError):
        return _deny("invalid or timezone-naive temporal evidence")

    if root_grant.parent_grant_id is not None:
        return _deny("root grant must not have a parent")
    if root_grant.issuer != "owner":
        return _deny("root grant was not issued by the owner")
    if root_grant.revoked:
        return _deny("root grant is revoked")
    if not (_utc(root_grant.not_before) <= current < _utc(root_grant.expires_at)):
        return _deny("root grant is not currently valid")
    if MERGE_ACTION not in root_grant.actions:
        return _deny("root delegation does not include merge authority")

    parent = root_grant
    expected_task_ids = [root_grant.task_id]
    for child in grants:
        if child.parent_grant_id != parent.grant_id:
            return _deny("delegation chain is broken or out of order")
        if child.issuer != parent.subject:
            return _deny("child grant issuer is not the parent delegate")
        if child.revoked:
            return _deny("a delegated grant in the lineage is revoked")
        if not _is_subset(child, parent):
            return _deny("child grant exceeds parent authority")
        if not (_utc(child.not_before) <= current < _utc(child.expires_at)):
            return _deny("a delegated grant is not currently valid")
        expected_task_ids.append(child.task_id)
        parent = child

    if executor_grant.grant_id != parent.grant_id:
        return _deny("executor grant does not match the end of the delegation chain")
    if executor_grant.revoked:
        return _deny("executor grant is revoked")
    if not (_utc(executor_grant.not_before) <= current < _utc(executor_grant.expires_at)):
        return _deny("executor grant is not currently valid")
    if executor_grant.subject != evidence.executor:
        return _deny("authenticated executor does not match grant subject")
    if MERGE_ACTION not in executor_grant.actions:
        return _deny("executor grant does not include merge authority")

    positions = []
    for task_id in expected_task_ids:
        if task_id not in evidence.task_chain:
            return _deny("delegation task is missing from task lineage")
        positions.append(evidence.task_chain.index(task_id))
    if positions != sorted(positions) or len(set(positions)) != len(positions):
        return _deny("task lineage does not preserve delegation order")

    if evidence.repository not in root_grant.repositories:
        return _deny("repository is outside the owner-to-AIX grant")
    if evidence.base_branch not in root_grant.base_branches:
        return _deny("base branch is outside the owner-to-AIX grant")
    if evidence.repository not in executor_grant.repositories:
        return _deny("repository is outside executor grant")
    if evidence.base_branch not in executor_grant.base_branches:
        return _deny("base branch is outside executor grant")

    if evidence.pull_request <= 0 or not evidence.head_sha:
        return _deny("PR identity or exact head SHA is missing")
    if not evidence.pr_open or evidence.pr_is_draft:
        return _deny("PR must be open and ready for review")
    if evidence.author == evidence.verifier:
        return _deny("PR author cannot be its sole independent verifier")
    if not evidence.verifier or evidence.verifier_approved_sha != evidence.head_sha:
        return _deny("independent verification is missing or bound to another SHA")
    if not evidence.tests_passed or evidence.test_evidence_sha != evidence.head_sha:
        return _deny("passing test evidence is missing or bound to another SHA")
    if not evidence.required_reviews_satisfied:
        return _deny("required reviews are not satisfied")
    if evidence.blocking_threads_remaining:
        return _deny("blocking review threads remain unresolved")
    if evidence.merge_conflicts:
        return _deny("PR has merge conflicts")

    return Decision(True, "all AIX merge policy checks passed", executor_grant.grant_id, evidence.head_sha)

import unittest
from datetime import datetime, timedelta, timezone

from aix_governance.merge_authorization import (
    Grant, MergeEvidence, authorize_merge, MERGE_ACTION,
)

NOW = datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)


def grant(grant_id="root", issuer="owner", subject="aix", task_id="root-task",
          parent=None, actions=None, repos=None, branches=None, revoked=False,
          start=None, end=None):
    return Grant(
        grant_id=grant_id, issuer=issuer, subject=subject, task_id=task_id,
        parent_grant_id=parent,
        actions=frozenset(actions if actions is not None else {MERGE_ACTION}),
        repositories=frozenset(repos if repos is not None else {"onlinestorefront365/Agent-Information-echange"}),
        base_branches=frozenset(branches if branches is not None else {"integration/aix-quik-unification"}),
        not_before=start or NOW - timedelta(hours=1),
        expires_at=end or NOW + timedelta(hours=1), revoked=revoked,
    )


def evidence(**changes):
    fields = dict(
        repository="onlinestorefront365/Agent-Information-echange", pull_request=12,
        base_branch="integration/aix-quik-unification", head_sha="abc123",
        task_chain=("root-task", "inventory-task"), executor="aix",
        author="worker-agent", verifier="independent-reviewer",
        verifier_approved_sha="abc123", test_evidence_sha="abc123",
        tests_passed=True, required_reviews_satisfied=True,
        blocking_threads_remaining=False, merge_conflicts=False,
        pr_open=True, pr_is_draft=False,
    )
    fields.update(changes)
    return MergeEvidence(**fields)


class MergeAuthorizationTests(unittest.TestCase):
    def test_root_grant_allows_aix_merge_without_per_pr_owner_approval(self):
        root = grant()
        decision = authorize_merge(root_grant=root, executor_grant=root,
                                   delegation_chain=(), evidence=evidence(), now=NOW)
        self.assertTrue(decision.allowed, decision.reason)

    def test_missing_merge_capability_denied(self):
        root = grant(actions={"repository.contents.read"})
        decision = authorize_merge(root_grant=root, executor_grant=root,
                                   delegation_chain=(), evidence=evidence(), now=NOW)
        self.assertFalse(decision.allowed)

    def test_branch_outside_root_grant_denied(self):
        root = grant(branches={"integration/aix-quik-unification"})
        decision = authorize_merge(root_grant=root, executor_grant=root,
                                   delegation_chain=(), evidence=evidence(base_branch="main"), now=NOW)
        self.assertFalse(decision.allowed)

    def test_expired_root_grant_denied(self):
        root = grant(end=NOW - timedelta(seconds=1))
        decision = authorize_merge(root_grant=root, executor_grant=root,
                                   delegation_chain=(), evidence=evidence(), now=NOW)
        self.assertFalse(decision.allowed)

    def test_child_cannot_expand_authority(self):
        root = grant()
        child = grant("child", issuer="aix", subject="worker-agent", task_id="inventory-task",
                      parent="root", branches={"main", "integration/aix-quik-unification"})
        ev = evidence(executor="worker-agent", task_chain=("root-task", "inventory-task"))
        decision = authorize_merge(root_grant=root, executor_grant=child,
                                   delegation_chain=(child,), evidence=ev, now=NOW)
        self.assertFalse(decision.allowed)
        self.assertIn("exceeds parent", decision.reason)

    def test_child_grant_must_be_issued_by_parent_delegate(self):
        root = grant()
        child = grant("child", issuer="unrelated-agent", subject="worker-agent", task_id="inventory-task",
                      parent="root")
        ev = evidence(executor="worker-agent", task_chain=("root-task", "inventory-task"))
        decision = authorize_merge(root_grant=root, executor_grant=child,
                                   delegation_chain=(child,), evidence=ev, now=NOW)
        self.assertFalse(decision.allowed)
        self.assertIn("issuer", decision.reason)

    def test_child_executor_needs_explicit_merge_capability(self):
        root = grant()
        child = grant("child", issuer="aix", subject="worker-agent", task_id="inventory-task",
                      parent="root", actions={"repository.contents.write"})
        ev = evidence(executor="worker-agent", task_chain=("root-task", "inventory-task"))
        decision = authorize_merge(root_grant=root, executor_grant=child,
                                   delegation_chain=(child,), evidence=ev, now=NOW)
        self.assertFalse(decision.allowed)

    def test_verification_must_bind_exact_head_sha(self):
        root = grant()
        ev = evidence(verifier_approved_sha="older-sha")
        decision = authorize_merge(root_grant=root, executor_grant=root,
                                   delegation_chain=(), evidence=ev, now=NOW)
        self.assertFalse(decision.allowed)

    def test_tests_must_bind_exact_head_sha(self):
        root = grant()
        ev = evidence(test_evidence_sha="older-sha")
        decision = authorize_merge(root_grant=root, executor_grant=root,
                                   delegation_chain=(), evidence=ev, now=NOW)
        self.assertFalse(decision.allowed)

    def test_author_cannot_be_independent_verifier(self):
        root = grant()
        ev = evidence(verifier="worker-agent")
        decision = authorize_merge(root_grant=root, executor_grant=root,
                                   delegation_chain=(), evidence=ev, now=NOW)
        self.assertFalse(decision.allowed)

    def test_revoked_child_denied(self):
        root = grant()
        child = grant("child", issuer="aix", subject="worker-agent", task_id="inventory-task",
                      parent="root", revoked=True)
        ev = evidence(executor="worker-agent", task_chain=("root-task", "inventory-task"))
        decision = authorize_merge(root_grant=root, executor_grant=child,
                                   delegation_chain=(child,), evidence=ev, now=NOW)
        self.assertFalse(decision.allowed)


if __name__ == "__main__":
    unittest.main()

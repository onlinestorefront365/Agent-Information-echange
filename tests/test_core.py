import unittest
from datetime import timedelta, timezone, datetime

from aix.core import AIX, AuthorizationRequest, Denied, HMACGrantSigner, ReplayDetected


class AIXCoreTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.aix = AIX(HMACGrantSigner(b"x" * 32))
        self.root = self.aix.issue_root_grant(
            authority_id="root-authority", agent_id="planner", principal_id="user-1",
            task_id="task-root", actions={"delegate", "read", "write"},
            resources={"dataset:alpha", "dataset:beta"},
            not_before=self.now - timedelta(seconds=1),
            expires_at=self.now + timedelta(minutes=10), now=self.now,
        )

    def request(self, grant, nonce="n-1", action="read", resource="dataset:alpha"):
        return AuthorizationRequest(
            request_id="req-" + nonce, nonce=nonce, agent_id=grant.agent_id,
            grant_id=grant.grant_id, task_id=grant.task_id, action=action,
            resource=resource, requested_at=self.now, policy_version="aix-policy-v1",
        )

    def test_authorized_request_executes(self):
        result = self.aix.execute(
            self.request(self.root), authenticated_agent_id="planner",
            operation=lambda: "executed", now=self.now,
        )
        self.assertEqual(result, "executed")

    def test_identity_is_injected_and_bound_to_grant(self):
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(self.root), authenticated_agent_id="impostor", now=self.now)

    def test_out_of_scope_action_is_denied(self):
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(self.root, action="delete"), authenticated_agent_id="planner", now=self.now)

    def test_delegation_attenuates_scope(self):
        child = self.aix.delegate(
            authenticated_agent_id="planner", parent_grant_id=self.root.grant_id,
            child_agent_id="worker", child_task_id="task-child",
            actions={"read"}, resources={"dataset:alpha"},
            not_before=self.now, expires_at=self.now + timedelta(minutes=2), now=self.now,
        )
        self.assertEqual(child.actions, frozenset({"read"}))
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(child, action="write"), authenticated_agent_id="worker", now=self.now)

    def test_child_cannot_outlive_parent(self):
        with self.assertRaises(Denied):
            self.aix.delegate(
                authenticated_agent_id="planner", parent_grant_id=self.root.grant_id,
                child_agent_id="worker", child_task_id="task-child",
                actions={"read"}, resources={"dataset:alpha"},
                not_before=self.now, expires_at=self.now + timedelta(hours=1), now=self.now,
            )

    def test_replay_is_rejected(self):
        req = self.request(self.root)
        self.aix.authorize(req, authenticated_agent_id="planner", now=self.now)
        with self.assertRaises(ReplayDetected):
            self.aix.authorize(req, authenticated_agent_id="planner", now=self.now)

    def test_parent_revocation_contains_descendant(self):
        child = self.aix.delegate(
            authenticated_agent_id="planner", parent_grant_id=self.root.grant_id,
            child_agent_id="worker", child_task_id="task-child",
            actions={"read"}, resources={"dataset:alpha"},
            not_before=self.now, expires_at=self.now + timedelta(minutes=2), now=self.now,
        )
        revoked = self.aix.revoke(self.root.grant_id, authority_id="security-admin", now=self.now)
        self.assertIn(child.grant_id, revoked)
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(child), authenticated_agent_id="worker", now=self.now)

    def test_audit_chain_verifies(self):
        self.aix.authorize(self.request(self.root), authenticated_agent_id="planner", now=self.now)
        self.assertTrue(self.aix.verify_audit_chain())


if __name__ == "__main__":
    unittest.main()

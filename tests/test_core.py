import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from aix import AIX, AuthorizationRequest, Denied, HMACSigner, ReplayDetected, parameters_digest


class Clock:
    def __init__(self):
        self.value = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    def __call__(self):
        return self.value


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "aix.sqlite3")
        self.clock = Clock()
        self.signer_key = b"s" * 32
        self.audit_key = b"a" * 32
        self.aix = self.new_aix()
        self.root = self.aix.issue_root_grant(
            authenticated_authority_id="human-root", authority_credential=b"owner-proof",
            agent_id="planner", principal_id="human", task_id="root-task",
            actions={"read", "delete", "delegate"},
            resources={"records:alpha"}, budget_limit=20,
            not_before=self.clock(), expires_at=self.clock() + timedelta(hours=1),
        )

    def tearDown(self):
        self.aix.close()
        self.tmp.cleanup()

    def new_aix(self):
        return AIX(
            HMACSigner(self.signer_key), database=self.db, audit_key=self.audit_key,
            trusted_authorities={"human-root"},
            authority_verifier=lambda authority, credential: (
                authority == "human-root" and credential == b"owner-proof"
            ),
            clock=self.clock,
        )

    def child(self, parent, agent, task, actions=None, budget=20):
        return self.aix.delegate(
            authenticated_agent_id=parent.agent_id, parent_grant_id=parent.grant_id,
            child_agent_id=agent, child_task_id=task,
            actions=set(actions or {"read", "delegate"}), resources={"records:alpha"},
            budget_limit=budget, not_before=self.clock(),
            expires_at=parent.expires_at,
        )

    def request(self, grant, action="read", nonce="nonce-1", params=None):
        params = params or {}
        return AuthorizationRequest(
            request_id="req-" + nonce, nonce=nonce, agent_id=grant.agent_id,
            grant_id=grant.grant_id, task_id=grant.task_id, action=action,
            resource="records:alpha", parameters_hash=parameters_digest(params),
            requested_at=self.clock(), policy_version="aix-policy-v1",
        )

    def test_recursive_delegation_has_no_fixed_depth_ceiling(self):
        current = self.root
        for index in range(12):
            current = self.child(current, f"agent-{index}", f"task-{index}")
        self.assertEqual(current.parent_task_id, "task-10")

    def test_child_can_only_redelegate_if_delegate_is_passed(self):
        child = self.child(self.root, "worker", "child-task")
        grandchild = self.child(child, "worker-2", "grandchild-task")
        self.assertEqual(grandchild.parent_grant_id, child.grant_id)
        nondelegable = self.child(self.root, "reader", "reader-task", actions={"read"})
        with self.assertRaises(Denied):
            self.child(nondelegable, "third", "third-task")

    def test_action_cannot_be_swapped_after_authorization(self):
        called = []
        self.aix.register_executor(action="read", resource="records:alpha",
                                   handler=lambda p: called.append("read") or "read")
        self.aix.register_executor(action="delete", resource="records:alpha",
                                   handler=lambda p: called.append("delete") or "deleted")
        request = self.request(self.root, action="read")
        self.assertEqual(self.aix.execute(request, authenticated_agent_id="planner"), "read")
        self.assertEqual(called, ["read"])
        with self.assertRaises(TypeError):
            self.aix.execute(request, authenticated_agent_id="planner",
                             operation=lambda: called.append("delete"))

    def test_execution_parameters_are_bound(self):
        self.aix.register_executor(action="read", resource="records:alpha", handler=lambda p: p)
        request = self.request(self.root, params={"record": "A"})
        with self.assertRaises(Denied):
            self.aix.execute(request, authenticated_agent_id="planner",
                             parameters={"record": "B"})

    def test_untrusted_name_cannot_issue_or_revoke(self):
        with self.assertRaises(Denied):
            self.aix.issue_root_grant(
                authenticated_authority_id="random-agent", authority_credential=b"forged", agent_id="x",
                principal_id="human", task_id="x", actions={"read"},
                resources={"records:alpha"}, budget_limit=1,
                not_before=self.clock(), expires_at=self.clock() + timedelta(minutes=1),
            )
        with self.assertRaises(Denied):
            self.aix.issue_root_grant(
                authenticated_authority_id="human-root", authority_credential=b"forged",
                agent_id="forger", principal_id="human", task_id="forged-task",
                actions={"read"}, resources={"records:alpha"}, budget_limit=1,
                not_before=self.clock(), expires_at=self.clock() + timedelta(minutes=1),
            )
        with self.assertRaises(Denied):
            self.aix.revoke(self.root.grant_id, authenticated_authority_id="random-agent",
                            authority_credential=b"forged")
        with self.assertRaises(Denied):
            self.aix.revoke(self.root.grant_id, authenticated_authority_id="human-root",
                            authority_credential=b"forged")

    def test_expired_grant_denied_using_trusted_clock(self):
        self.clock.value += timedelta(hours=2)
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(self.root), authenticated_agent_id="planner")

    def test_revocation_and_nonce_survive_restart(self):
        request = self.request(self.root)
        self.aix.authorize(request, authenticated_agent_id="planner")
        self.aix.revoke(self.root.grant_id, authenticated_authority_id="human-root",
                        authority_credential=b"owner-proof")
        self.aix.close()
        self.aix = self.new_aix()
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(self.root, nonce="nonce-2"),
                               authenticated_agent_id="planner")
        with self.assertRaises(ReplayDetected):
            self.aix.authorize(request, authenticated_agent_id="planner")

    def test_audit_tampering_is_detected(self):
        self.aix.authorize(self.request(self.root), authenticated_agent_id="planner")
        self.assertTrue(self.aix.verify_audit_chain())
        self.aix.db.execute("UPDATE audit SET event='{}' WHERE sequence=1")
        self.assertFalse(self.aix.verify_audit_chain())

    def test_denials_and_failed_executions_are_audited(self):
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(self.root, action="unknown"),
                               authenticated_agent_id="planner")
        self.aix.register_executor(action="read", resource="records:alpha",
                                   handler=lambda p: (_ for _ in ()).throw(RuntimeError("boom")))
        with self.assertRaises(RuntimeError):
            self.aix.execute(self.request(self.root, nonce="failure"),
                             authenticated_agent_id="planner")
        types = [json.loads(row[0])["type"] for row in self.aix.db.execute(
            "SELECT event FROM audit ORDER BY sequence"
        )]
        self.assertIn("authorization_denied", types)
        self.assertIn("execution_failed", types)

    def test_descendant_spending_uses_one_shared_ancestor_budget(self):
        # Build a separate one-operation root so descendants cannot multiply its budget.
        small = self.aix.issue_root_grant(
            authenticated_authority_id="human-root", authority_credential=b"owner-proof", agent_id="budget-parent",
            principal_id="human", task_id="budget-root",
            actions={"read", "delegate"}, resources={"records:alpha"},
            budget_limit=2, not_before=self.clock(),
            expires_at=self.clock() + timedelta(hours=1),
        )
        child = self.aix.delegate(
            authenticated_agent_id=small.agent_id, parent_grant_id=small.grant_id,
            child_agent_id="budget-child", child_task_id="budget-child-task",
            actions={"read"}, resources={"records:alpha"}, budget_limit=2,
            not_before=self.clock(), expires_at=small.expires_at,
        )
        self.aix.authorize(self.request(child, nonce="budget-1"),
                           authenticated_agent_id="budget-child")
        self.aix.authorize(self.request(child, nonce="budget-2"),
                           authenticated_agent_id="budget-child")
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(child, nonce="budget-3"),
                               authenticated_agent_id="budget-child")


    def test_host_defined_operation_cost_is_charged(self):
        limited = self.aix.issue_root_grant(
            authenticated_authority_id="human-root", authority_credential=b"owner-proof", agent_id="metered",
            principal_id="human", task_id="metered-task",
            actions={"read"}, resources={"records:alpha"}, budget_limit=2,
            not_before=self.clock(), expires_at=self.clock() + timedelta(minutes=5),
        )
        self.aix.register_executor(
            action="read", resource="records:alpha", budget_cost=3,
            handler=lambda p: "should not execute",
        )
        req = self.request(limited, nonce="metered-cost")
        with self.assertRaises(Denied):
            self.aix.execute(req, authenticated_agent_id="metered")

    def test_parent_revocation_contains_all_descendants(self):
        child = self.child(self.root, "worker", "child-task")
        grandchild = self.child(child, "worker-2", "grandchild-task")
        revoked = self.aix.revoke(self.root.grant_id, authenticated_authority_id="human-root",
                        authority_credential=b"owner-proof")
        self.assertEqual(revoked, {self.root.grant_id, child.grant_id, grandchild.grant_id})
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(grandchild), authenticated_agent_id="worker-2")


if __name__ == "__main__":
    unittest.main()

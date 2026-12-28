"""Tests for the additive kernel APIs used by the execution-plane enforcement layer."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from aix import AIX, AuthorizationRequest, Denied, HMACSigner, parameters_digest


class Clock:
    def __init__(self):
        self.value = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.value


class KernelExtensionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.aix = AIX(
            HMACSigner(b"s" * 32), database=os.path.join(self.tmp.name, "k.sqlite3"),
            audit_key=b"a" * 32, trusted_authorities={"root"},
            authority_verifier=lambda a, c: a == "root" and c == b"proof",
            clock=self.clock,
        )
        self.root = self.aix.issue_root_grant(
            authenticated_authority_id="root", authority_credential=b"proof",
            agent_id="planner", principal_id="tenant", task_id="t0",
            actions={"read", "delegate"}, resources={"r"}, budget_limit=10,
            not_before=self.clock(), expires_at=self.clock() + timedelta(hours=1),
        )

    def tearDown(self):
        self.aix.close()
        self.tmp.cleanup()

    def request(self, nonce, grant=None):
        grant = grant or self.root
        return AuthorizationRequest(
            "req-" + nonce, nonce, grant.agent_id, grant.grant_id, grant.task_id,
            "read", "r", parameters_digest({}), self.clock(), "aix-policy-v1")

    def test_now_returns_kernel_clock(self):
        self.assertEqual(self.aix.now(), self.clock())

    def test_budget_cost_is_charged_and_validated(self):
        for bad in (0, -1, True, 1.5, "2"):
            with self.subTest(cost=bad):
                with self.assertRaises(ValueError):
                    self.aix.authorize(self.request("bad"), authenticated_agent_id="planner",
                                       budget_cost=bad)
        self.aix.authorize(self.request("a"), authenticated_agent_id="planner", budget_cost=6)
        with self.assertRaisesRegex(Denied, "budget exhausted"):
            self.aix.authorize(self.request("b"), authenticated_agent_id="planner", budget_cost=5)
        self.aix.authorize(self.request("c"), authenticated_agent_id="planner", budget_cost=4)

    def test_grant_lineage_is_leaf_first_and_validated(self):
        child = self.aix.delegate(
            authenticated_agent_id="planner", parent_grant_id=self.root.grant_id,
            child_agent_id="worker", child_task_id="t1", actions={"read"}, resources={"r"},
            budget_limit=5, not_before=self.clock(), expires_at=self.root.expires_at)
        chain = self.aix.grant_lineage(child.grant_id)
        self.assertEqual([g.agent_id for g in chain], ["worker", "planner"])
        self.aix.revoke(self.root.grant_id, authenticated_authority_id="root",
                        authority_credential=b"proof")
        with self.assertRaisesRegex(Denied, "revoked"):
            self.aix.grant_lineage(child.grant_id)
        with self.assertRaisesRegex(Denied, "unknown grant"):
            self.aix.grant_lineage("does-not-exist")

    def test_enforcement_events_are_restricted_and_audited(self):
        self.aix.record_enforcement_event("enforcement_test", {"request_id": "req-1"})
        self.assertTrue(self.aix.verify_audit_chain())
        for event_type, details in (
            ("authorization_allowed", {"request_id": "r"}),      # kernel-owned type
            ("enforcement_test", {}),                             # no request id
            ("enforcement_test", {"request_id": ""}),
            (None, {"request_id": "r"}),
        ):
            with self.subTest(event_type=event_type, details=details):
                with self.assertRaises(ValueError):
                    self.aix.record_enforcement_event(event_type, details)
        row = self.aix.db.execute(
            "SELECT COUNT(*) FROM audit WHERE event LIKE '%enforcement_test%'").fetchone()
        self.assertEqual(row[0], 1)


if __name__ == "__main__":
    unittest.main()

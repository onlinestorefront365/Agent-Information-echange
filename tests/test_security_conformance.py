"""Adversarial conformance tests for the AIX-001 security baseline.

These tests exercise the current integration-branch reference kernel. They do not
certify production transport identity, distributed deployment, or complete mediation.
"""
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from aix import AIX, AuthorizationRequest, Denied, HMACSigner, ReplayDetected, parameters_digest


class Clock:
    def __init__(self):
        from datetime import datetime, timezone
        self.value = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.value


class SecurityConformanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.database = os.path.join(self.tmp.name, "aix-conformance.sqlite3")
        self.clock = Clock()
        self.signer_key = b"s" * 32
        self.audit_key = b"a" * 32
        self.instances = []
        self.aix = self.new_aix()
        self.root = self.aix.issue_root_grant(
            authenticated_authority_id="human-root",
            authority_credential=b"owner-proof",
            agent_id="planner",
            principal_id="human",
            task_id="root-task",
            actions={"read", "delete", "delegate"},
            resources={"records:alpha"},
            budget_limit=500,
            not_before=self.clock(),
            expires_at=self.clock() + timedelta(hours=1),
        )

    def tearDown(self):
        for instance in self.instances:
            instance.close()
        self.tmp.cleanup()

    def new_aix(self):
        instance = AIX(
            HMACSigner(self.signer_key),
            database=self.database,
            audit_key=self.audit_key,
            trusted_authorities={"human-root"},
            authority_verifier=lambda authority, credential: (
                authority == "human-root" and credential == b"owner-proof"
            ),
            clock=self.clock,
        )
        self.instances.append(instance)
        return instance

    def delegate(self, parent, *, agent, task, actions=None, resources=None,
                 budget=None, not_before=None, expires_at=None):
        return self.aix.delegate(
            authenticated_agent_id=parent.agent_id,
            parent_grant_id=parent.grant_id,
            child_agent_id=agent,
            child_task_id=task,
            actions=set(actions if actions is not None else {"read", "delegate"}),
            resources=set(resources if resources is not None else {"records:alpha"}),
            budget_limit=parent.budget_limit if budget is None else budget,
            not_before=self.clock() if not_before is None else not_before,
            expires_at=parent.expires_at if expires_at is None else expires_at,
        )

    def request(self, grant, *, nonce="unique-nonce", action="read"):
        return AuthorizationRequest(
            request_id="request-" + nonce,
            nonce=nonce,
            agent_id=grant.agent_id,
            grant_id=grant.grant_id,
            task_id=grant.task_id,
            action=action,
            resource="records:alpha",
            parameters_hash=parameters_digest({}),
            requested_at=self.clock(),
            policy_version="aix-policy-v1",
        )

    def test_recursive_delegation_exceeds_legacy_eight_level_limit(self):
        current = self.root
        for index in range(64):
            current = self.delegate(
                current, agent=f"agent-{index}", task=f"task-{index}"
            )
        self.assertEqual(current.parent_task_id, "task-62")
        self.assertEqual(current.parent_grant_id is not None, True)

    def test_child_cannot_expand_actions_resources_budget_or_expiry(self):
        parent = self.delegate(
            self.root, agent="scoped-parent", task="scoped-parent-task",
            actions={"read", "delegate"}, budget=10,
        )
        with self.subTest("action escalation"):
            with self.assertRaises(Denied):
                self.delegate(parent, agent="bad-action", task="bad-action-task",
                              actions={"delete"})
        with self.subTest("resource escalation"):
            with self.assertRaises(Denied):
                self.delegate(parent, agent="bad-resource", task="bad-resource-task",
                              resources={"records:beta"})
        with self.subTest("budget escalation"):
            with self.assertRaises(Denied):
                self.delegate(parent, agent="bad-budget", task="bad-budget-task",
                              budget=11)
        with self.subTest("temporal escalation"):
            with self.assertRaises(Denied):
                self.delegate(
                    parent, agent="bad-time", task="bad-time-task",
                    expires_at=parent.expires_at + timedelta(seconds=1),
                )

    def test_non_delegable_child_cannot_create_grandchild(self):
        child = self.delegate(
            self.root, agent="reader", task="reader-task", actions={"read"}
        )
        with self.assertRaises(Denied):
            self.delegate(child, agent="third-party", task="third-task")

    def test_signed_but_inconsistent_parent_task_lineage_is_denied(self):
        child = self.delegate(self.root, agent="worker", task="worker-task")
        row = self.aix.db.execute(
            "SELECT payload FROM grants WHERE grant_id=?", (child.grant_id,)
        ).fetchone()
        payload = json.loads(row[0])
        payload["parent_task_id"] = "forged-parent-task"
        signature = self.aix.signer.sign(payload)
        self.aix.db.execute(
            "UPDATE grants SET payload=?, signature=? WHERE grant_id=?",
            (json.dumps(payload, sort_keys=True, separators=(",", ":")),
             signature, child.grant_id),
        )
        with self.assertRaises(Denied):
            self.aix.authorize(
                self.request(child), authenticated_agent_id="worker"
            )

    def test_delegation_cycle_is_denied(self):
        child = self.delegate(self.root, agent="worker", task="worker-task")
        row = self.aix.db.execute(
            "SELECT payload FROM grants WHERE grant_id=?", (child.grant_id,)
        ).fetchone()
        payload = json.loads(row[0])
        payload["parent_grant_id"] = child.grant_id
        signature = self.aix.signer.sign(payload)
        self.aix.db.execute(
            "UPDATE grants SET payload=?, signature=? WHERE grant_id=?",
            (json.dumps(payload, sort_keys=True, separators=(",", ":")),
             signature, child.grant_id),
        )
        with self.assertRaises(Denied):
            self.aix.authorize(
                self.request(child), authenticated_agent_id="worker"
            )

    def test_nonce_is_single_use_under_concurrent_live_kernel_instances(self):
        other = self.new_aix()
        request = self.request(self.root, nonce="shared-live-instance-nonce")
        barrier = Barrier(2)

        def attempt(instance):
            barrier.wait()
            try:
                instance.authorize(request, authenticated_agent_id="planner")
                return "allowed"
            except ReplayDetected:
                return "replay-denied"

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt, (self.aix, other)))

        self.assertCountEqual(outcomes, ["allowed", "replay-denied"])

    def test_ancestor_revocation_is_visible_to_another_live_instance(self):
        other = self.new_aix()
        child = self.delegate(self.root, agent="worker", task="worker-task")
        self.aix.revoke(
            self.root.grant_id,
            authenticated_authority_id="human-root",
            authority_credential=b"owner-proof",
        )
        with self.assertRaises(Denied):
            other.authorize(
                self.request(child), authenticated_agent_id="worker"
            )

    def test_stale_and_future_requests_outside_clock_skew_are_denied(self):
        stale = self.request(self.root, nonce="stale")
        stale = AuthorizationRequest(
            **{**stale.__dict__, "requested_at": stale.requested_at - timedelta(minutes=5)}
        )
        with self.assertRaises(Denied):
            self.aix.authorize(stale, authenticated_agent_id="planner")

        future = self.request(self.root, nonce="future")
        future = AuthorizationRequest(
            **{**future.__dict__, "requested_at": future.requested_at + timedelta(minutes=5)}
        )
        with self.assertRaises(Denied):
            self.aix.authorize(future, authenticated_agent_id="planner")


if __name__ == "__main__":
    unittest.main()

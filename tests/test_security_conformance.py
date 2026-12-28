"""Adversarial conformance tests for the AIX-001 security baseline (hardened in AIX-002).

These tests exercise the current integration-branch reference kernel. They do not
certify production transport identity, distributed deployment, or complete mediation.

Tests decorated with ``unittest.expectedFailure`` encode a security property the
reference kernel does NOT yet provide. Each one is a recorded finding (see
SECURITY-CONFORMANCE.md, "Known findings"). When a kernel fix makes one pass,
unittest reports an unexpected success, which forces the decorator to be removed
and the finding to be closed deliberately.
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
        return self.raw_request(grant.grant_id, grant.agent_id, grant.task_id,
                                nonce=nonce, action=action)

    def raw_request(self, grant_id, agent_id, task_id, *, nonce="unique-nonce", action="read"):
        return AuthorizationRequest(
            request_id="request-" + nonce,
            nonce=nonce,
            agent_id=agent_id,
            grant_id=grant_id,
            task_id=task_id,
            action=action,
            resource="records:alpha",
            parameters_hash=parameters_digest({}),
            requested_at=self.clock(),
            policy_version="aix-policy-v1",
        )

    def stored_payload(self, grant):
        row = self.aix.db.execute(
            "SELECT payload FROM grants WHERE grant_id=?", (grant.grant_id,)
        ).fetchone()
        return json.loads(row[0])

    def rewrite_grant(self, grant, payload, *, resign):
        """Simulate a writer that can alter stored grants. With resign=True the
        writer also holds the signing key; with resign=False it holds only
        database write access."""
        signature = self.aix.signer.sign(payload) if resign else None
        if signature is None:
            row = self.aix.db.execute(
                "SELECT signature FROM grants WHERE grant_id=?", (grant.grant_id,)
            ).fetchone()
            signature = row[0]
        self.aix.db.execute(
            "UPDATE grants SET payload=?, signature=? WHERE grant_id=?",
            (json.dumps(payload, sort_keys=True, separators=(",", ":")),
             signature, grant.grant_id),
        )

    # ------------------------------------------------------------------
    # Delegation: depth, attenuation, explicit delegability
    # ------------------------------------------------------------------

    def test_recursive_delegation_exceeds_legacy_eight_level_limit(self):
        current = self.root
        for index in range(64):
            current = self.delegate(
                current, agent=f"agent-{index}", task=f"task-{index}"
            )
        self.assertEqual(current.parent_task_id, "task-62")
        self.assertEqual(current.parent_grant_id is not None, True)

    def test_authorization_and_midchain_revocation_work_at_depth_64(self):
        chain = [self.root]
        for index in range(64):
            chain.append(self.delegate(
                chain[-1], agent=f"agent-{index}", task=f"task-{index}"))
        leaf = chain[-1]
        self.aix.authorize(self.request(leaf, nonce="deep-ok"),
                           authenticated_agent_id=leaf.agent_id)

        self.aix.revoke(chain[32].grant_id, authenticated_authority_id="human-root",
                        authority_credential=b"owner-proof")
        for grant in (chain[32], chain[40], leaf):
            with self.assertRaisesRegex(Denied, "revoked"):
                self.aix.authorize(self.request(grant, nonce="after-" + grant.grant_id),
                                   authenticated_agent_id=grant.agent_id)
        # Revocation contains descendants only; ancestors keep working.
        self.aix.authorize(self.request(chain[31], nonce="above-revoked"),
                           authenticated_agent_id=chain[31].agent_id)

    def test_child_cannot_expand_actions_resources_budget_or_expiry(self):
        parent = self.delegate(
            self.root, agent="scoped-parent", task="scoped-parent-task",
            actions={"read", "delegate"}, budget=10,
        )
        with self.subTest("action escalation"):
            with self.assertRaisesRegex(Denied, "child actions exceed parent authority"):
                self.delegate(parent, agent="bad-action", task="bad-action-task",
                              actions={"delete"})
        with self.subTest("resource escalation"):
            with self.assertRaisesRegex(Denied, "child resources exceed parent authority"):
                self.delegate(parent, agent="bad-resource", task="bad-resource-task",
                              resources={"records:beta"})
        with self.subTest("budget escalation"):
            with self.assertRaisesRegex(Denied, "child budget exceeds parent budget ceiling"):
                self.delegate(parent, agent="bad-budget", task="bad-budget-task",
                              budget=11)
        with self.subTest("temporal escalation"):
            with self.assertRaisesRegex(Denied, "child temporal window exceeds parent validity"):
                self.delegate(
                    parent, agent="bad-time", task="bad-time-task",
                    expires_at=parent.expires_at + timedelta(seconds=1),
                )

    def test_non_delegable_child_cannot_create_grandchild(self):
        child = self.delegate(
            self.root, agent="reader", task="reader-task", actions={"read"}
        )
        # The grandchild requests only actions the parent holds, so the denial can
        # come only from the missing 'delegate' capability, not from attenuation.
        with self.assertRaisesRegex(Denied, "parent grant does not permit delegation"):
            self.delegate(child, agent="third-party", task="third-task",
                          actions={"read"})

    # ------------------------------------------------------------------
    # Lineage and integrity of stored grants
    # ------------------------------------------------------------------

    def test_signed_but_inconsistent_parent_task_lineage_is_denied(self):
        child = self.delegate(self.root, agent="worker", task="worker-task")
        payload = self.stored_payload(child)
        payload["parent_task_id"] = "forged-parent-task"
        self.rewrite_grant(child, payload, resign=True)
        with self.assertRaisesRegex(Denied, "violates parent constraints"):
            self.aix.authorize(
                self.request(child), authenticated_agent_id="worker"
            )

    def test_delegation_cycle_is_denied(self):
        child = self.delegate(self.root, agent="worker", task="worker-task")
        payload = self.stored_payload(child)
        payload["parent_grant_id"] = child.grant_id
        self.rewrite_grant(child, payload, resign=True)
        with self.assertRaisesRegex(Denied, "cycle"):
            self.aix.authorize(
                self.request(child), authenticated_agent_id="worker"
            )

    def test_grant_modified_by_database_writer_without_signing_key_is_denied(self):
        child = self.delegate(self.root, agent="worker", task="worker-task",
                              actions={"read", "delegate"})
        payload = self.stored_payload(child)
        payload["actions"] = ["delegate", "delete", "read"]
        self.rewrite_grant(child, payload, resign=False)
        with self.assertRaisesRegex(Denied, "signature is invalid"):
            self.aix.authorize(
                self.request(child, action="delete"), authenticated_agent_id="worker"
            )

    def test_grant_row_inserted_by_database_writer_without_signing_key_is_denied(self):
        payload = self.stored_payload(self.root)
        payload.update({"grant_id": "forged-grant", "agent_id": "attacker"})
        self.aix.db.execute(
            "INSERT INTO grants(grant_id,payload,signature) VALUES(?,?,?)",
            ("forged-grant", json.dumps(payload, sort_keys=True, separators=(",", ":")),
             "0" * 64),
        )
        with self.assertRaisesRegex(Denied, "signature is invalid"):
            self.aix.authorize(
                self.raw_request("forged-grant", "attacker", "root-task"),
                authenticated_agent_id="attacker",
            )

    # ------------------------------------------------------------------
    # Replay, revocation visibility, request freshness
    # ------------------------------------------------------------------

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
        with self.assertRaisesRegex(Denied, "revoked"):
            other.authorize(
                self.request(child), authenticated_agent_id="worker"
            )

    def test_stale_and_future_requests_outside_clock_skew_are_denied(self):
        stale = self.request(self.root, nonce="stale")
        stale = AuthorizationRequest(
            **{**stale.__dict__, "requested_at": stale.requested_at - timedelta(minutes=5)}
        )
        with self.assertRaisesRegex(Denied, "stale or outside clock-skew"):
            self.aix.authorize(stale, authenticated_agent_id="planner")

        future = self.request(self.root, nonce="future")
        future = AuthorizationRequest(
            **{**future.__dict__, "requested_at": future.requested_at + timedelta(minutes=5)}
        )
        with self.assertRaisesRegex(Denied, "stale or outside clock-skew"):
            self.aix.authorize(future, authenticated_agent_id="planner")

    # ------------------------------------------------------------------
    # Known findings: properties the reference kernel does not yet provide.
    # Each test states the DESIRED behavior and is expected to fail today.
    # ------------------------------------------------------------------

    @unittest.expectedFailure
    def test_FINDING_task_ids_must_not_repeat_within_a_lineage(self):
        """FINDING-01 (LINEAGE-01): T0 -> T1 -> T0 is accepted through the
        public delegate() API, so task IDs are not unique within a lineage."""
        child = self.delegate(self.root, agent="a1", task="t1")
        with self.assertRaises(Denied):
            self.delegate(child, agent="loop", task="root-task")

    @unittest.expectedFailure
    def test_FINDING_revocation_survives_deletion_of_revoked_rows(self):
        """FINDING-02 (REVOKE-01): revocation state is an unauthenticated table;
        a database-only writer can delete rows and revive a revoked grant."""
        child = self.delegate(self.root, agent="worker", task="worker-task")
        self.aix.revoke(child.grant_id, authenticated_authority_id="human-root",
                        authority_credential=b"owner-proof")
        self.aix.db.execute("DELETE FROM revoked")
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(child), authenticated_agent_id="worker")

    @unittest.expectedFailure
    def test_FINDING_replay_protection_survives_deletion_of_nonce_rows(self):
        """FINDING-03 (REPLAY-01): consumed nonces are unauthenticated rows; a
        database-only writer can delete them and replay a request."""
        request = self.request(self.root, nonce="replayed")
        self.aix.authorize(request, authenticated_agent_id="planner")
        self.aix.db.execute("DELETE FROM nonces")
        with self.assertRaises(ReplayDetected):
            self.aix.authorize(request, authenticated_agent_id="planner")

    @unittest.expectedFailure
    def test_FINDING_budget_exhaustion_survives_counter_reset(self):
        """FINDING-04 (BUDGET-01): budget counters are unauthenticated rows; a
        database-only writer can reset consumption to zero."""
        child = self.delegate(self.root, agent="worker", task="worker-task", budget=1)
        self.aix.authorize(self.request(child, nonce="n1"), authenticated_agent_id="worker")
        with self.assertRaisesRegex(Denied, "budget exhausted"):
            self.aix.authorize(self.request(child, nonce="n2"), authenticated_agent_id="worker")
        self.aix.db.execute("UPDATE budgets SET consumed=0")
        with self.assertRaises(Denied):
            self.aix.authorize(self.request(child, nonce="n3"), authenticated_agent_id="worker")

    @unittest.expectedFailure
    def test_FINDING_audit_tail_truncation_is_detected(self):
        """FINDING-05 (AUDIT-01): deleting the newest audit rows leaves a chain
        that still verifies. Detection needs an externally anchored head."""
        for index in range(3):
            self.aix.authorize(self.request(self.root, nonce=f"audit-{index}"),
                               authenticated_agent_id="planner")
        self.assertTrue(self.aix.verify_audit_chain())
        self.aix.db.execute(
            "DELETE FROM audit WHERE sequence > (SELECT MAX(sequence) - 2 FROM audit)")
        self.assertFalse(self.aix.verify_audit_chain())


if __name__ == "__main__":
    unittest.main()

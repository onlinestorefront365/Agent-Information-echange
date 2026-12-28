"""Tests for AIX-governed Quik-derived enforcement (aix.enforcement)."""
import asyncio
import dataclasses
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from unittest import mock

try:
    from pydantic import BaseModel, ConfigDict
    from aix.enforcement import (
        APPROVAL_ACTION, ApprovalConflict, ApprovalService, ExecutionContext,
        GuardedPipeline, InMemoryApprovalStore, OWNERSHIP_NOT_APPLICABLE,
        PipelineStatus, RiskTier, TicketStatus, ToolRegistry,
    )
    HAVE_PYDANTIC = True
except ImportError:  # pragma: no cover
    HAVE_PYDANTIC = False

from aix import AIX, AuthorizationRequest, Denied, HMACSigner, parameters_digest

TOOLS = {"get_order": ("order.read", "orders"), "issue_refund": ("order.refund", "orders"),
         "slow": ("order.read", "orders"), "boom": ("order.read", "orders"),
         "flaky_risk": ("order.read", "orders")}
APPROVALS = "approvals:issue_refund"


class Clock:
    def __init__(self):
        self.value = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.value


class FakeDB:
    def __init__(self):
        self.calls = 0
        self.orders = {"ORD-1": {"tenant_id": "tenant-a"}, "ORD-2": {"tenant_id": "tenant-b"}}

    async def fetch_one(self, query, params):
        self.calls += 1
        row = self.orders.get(params["order_id"])
        return row if row and row["tenant_id"] == params["tenant_id"] else None


@unittest.skipUnless(HAVE_PYDANTIC, "pydantic is required for aix.enforcement")
class EnforcementTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.aix = AIX(
            HMACSigner(b"s" * 32), database=os.path.join(self.tmp.name, "e.sqlite3"),
            audit_key=b"a" * 32, trusted_authorities={"human-root"},
            authority_verifier=lambda a, c: a == "human-root" and c == b"proof",
            clock=self.clock)
        self.db = FakeDB()
        self.executed = []
        self.seen_ctx = []
        self.registry = self.build_registry()
        self.store = InMemoryApprovalStore(ttl_seconds=900)
        self.service = ApprovalService(self.aix, self.store)
        self.pipeline = self.make_pipeline()

        end = self.clock() + timedelta(hours=1)
        self.root = self.root_grant("planner", "root-task", {
            "order.read", "order.refund", "approval.decide", "delegate"},
            {"orders", APPROVALS}, 100)
        self.worker = self.child(self.root, "worker", "worker-task",
                                 {"order.read", "order.refund", "approval.decide", "delegate"},
                                 {"orders", APPROVALS}, 80)
        self.plain = self.child(self.root, "plain", "plain-task", {"order.read"}, {"orders"}, 10)
        self.sibling = self.child(self.root, "sibling-reviewer", "sibling-task",
                                  {"approval.decide"}, {APPROVALS}, 10)
        self.reviewer1 = self.root_grant("reviewer-1", "review-1", {"approval.decide"},
                                         {APPROVALS}, 40)
        self.reviewer2 = self.root_grant("reviewer-2", "review-2", {"approval.decide"},
                                         {APPROVALS}, 40)
        self.end = end

    def tearDown(self):
        self.aix.close()
        self.tmp.cleanup()

    # ---------------------------------------------------------------- fixtures

    def root_grant(self, agent, task, actions, resources, budget):
        return self.aix.issue_root_grant(
            authenticated_authority_id="human-root", authority_credential=b"proof",
            agent_id=agent, principal_id="tenant-a", task_id=task, actions=set(actions),
            resources=set(resources), budget_limit=budget, not_before=self.clock(),
            expires_at=self.clock() + timedelta(hours=1))

    def child(self, parent, agent, task, actions, resources, budget):
        return self.aix.delegate(
            authenticated_agent_id=parent.agent_id, parent_grant_id=parent.grant_id,
            child_agent_id=agent, child_task_id=task, actions=set(actions),
            resources=set(resources), budget_limit=budget, not_before=self.clock(),
            expires_at=parent.expires_at)

    def build_registry(self):
        class OrderArgs(BaseModel):
            model_config = ConfigDict(extra="forbid")
            order_id: str

        class RefundArgs(BaseModel):
            model_config = ConfigDict(extra="forbid")
            order_id: str
            amount_usd: float

        self.OrderArgs, self.RefundArgs = OrderArgs, RefundArgs

        async def owns_order(args, ctx, db):
            row = await db.fetch_one("SELECT tenant_id FROM orders WHERE order_id=:order_id "
                                     "AND tenant_id=:tenant_id",
                                     {"order_id": args.order_id, "tenant_id": ctx.tenant_id})
            return row is not None

        def refund_risk(args, ctx):
            return RiskTier.HIGH if args.amount_usd > 100 else RiskTier.LOW

        def broken_risk(args, ctx):
            raise RuntimeError("cannot evaluate")

        registry = ToolRegistry()
        spec = lambda name: dict(name=name, action=TOOLS[name][0], resource=TOOLS[name][1])

        @registry.register(**spec("get_order"), input_model=OrderArgs, base_risk=RiskTier.LOW,
                           ownership=owns_order)
        async def get_order(args, ctx):
            self.executed.append(("get_order", args.order_id))
            self.seen_ctx.append(ctx)
            return {"order_id": args.order_id}

        @registry.register(**spec("issue_refund"), input_model=RefundArgs,
                           base_risk=RiskTier.MEDIUM, ownership=owns_order,
                           dynamic_risk=refund_risk, budget_cost=5)
        async def issue_refund(args, ctx):
            self.executed.append(("issue_refund", args.order_id, args.amount_usd))
            return {"refunded": args.amount_usd}

        @registry.register(**spec("slow"), input_model=OrderArgs, base_risk=RiskTier.LOW,
                           ownership=OWNERSHIP_NOT_APPLICABLE, timeout_seconds=0.05)
        async def slow(args, ctx):
            await asyncio.sleep(1)

        @registry.register(**spec("boom"), input_model=OrderArgs, base_risk=RiskTier.LOW,
                           ownership=OWNERSHIP_NOT_APPLICABLE)
        async def boom(args, ctx):
            raise RuntimeError("secret internal detail")

        @registry.register(**spec("flaky_risk"), input_model=OrderArgs, base_risk=RiskTier.LOW,
                           ownership=OWNERSHIP_NOT_APPLICABLE, dynamic_risk=broken_risk)
        async def flaky(args, ctx):
            self.executed.append(("flaky_risk",))

        return registry

    def make_pipeline(self, *, approvals=True, registry=None):
        return GuardedPipeline(
            aix=self.aix, registry=registry or self.registry, db_factory=lambda: self.db,
            tenant_resolver=lambda grant: grant.principal_id,
            approvals=self.service if approvals else None)

    def request(self, grant, tool, args, nonce, *, action=None, resource=None):
        a, r = TOOLS[tool]
        return AuthorizationRequest(
            "req-" + nonce, nonce, grant.agent_id, grant.grant_id, grant.task_id,
            action or a, resource or r, parameters_digest(args), self.clock(), "aix-policy-v1")

    async def call(self, grant, tool, args, nonce, *, pipeline=None, **kw):
        request = self.request(grant, tool, args, nonce, **kw)
        return await (pipeline or self.pipeline).dispatch(
            request, authenticated_agent_id=grant.agent_id, tool_name=tool, raw_args=args)

    def decide(self, ticket_id, approved, reviewer, nonce, *, approved_in_request=None):
        flag = approved if approved_in_request is None else approved_in_request
        request = AuthorizationRequest(
            "req-" + nonce, nonce, reviewer.agent_id, reviewer.grant_id, reviewer.task_id,
            APPROVAL_ACTION, APPROVALS,
            ApprovalService.decision_parameters_hash(ticket_id, flag),
            self.clock(), "aix-policy-v1")
        return self.service.decide(ticket_id, approved=approved, request=request,
                                   authenticated_reviewer_id=reviewer.agent_id)

    def events(self):
        rows = self.aix.db.execute("SELECT event FROM audit ORDER BY sequence").fetchall()
        return [json.loads(r[0])["type"] for r in rows]

    async def pending_refund(self, nonce, amount=500.0):
        args = {"order_id": "ORD-1", "amount_usd": amount}
        result = await self.call(self.worker, "issue_refund", args, nonce)
        self.assertEqual(result.status, PipelineStatus.PENDING_APPROVAL, result.error)
        return result.approval_ticket_id, args

    # ------------------------------------------------- flow and audit evidence

    async def test_authorized_call_executes_with_grant_derived_context_and_audit(self):
        result = await self.call(self.worker, "get_order", {"order_id": "ORD-1"}, "n1")
        self.assertEqual(result.status, PipelineStatus.ALLOWED, result.error)
        self.assertTrue(result.audit_complete)
        ctx = self.seen_ctx[0]
        self.assertEqual((ctx.grant_id, ctx.agent_id, ctx.tenant_id),
                         (self.worker.grant_id, "worker", "tenant-a"))
        self.assertEqual(ctx.actions, self.worker.actions)
        events = self.events()
        self.assertLess(events.index("authorization_allowed"),
                        events.index("enforcement_execution_started"))
        self.assertLess(events.index("enforcement_execution_started"),
                        events.index("enforcement_executed"))
        self.assertTrue(self.aix.verify_audit_chain())

    # ------------------------------------- 1. ambient roles never override AIX

    async def test_revoked_grant_stops_before_any_enforcement_stage(self):
        self.aix.revoke(self.worker.grant_id, authenticated_authority_id="human-root",
                        authority_credential=b"proof")
        result = await self.call(self.worker, "get_order", {"order_id": "ORD-1"}, "n1")
        self.assertEqual(result.status, PipelineStatus.DENIED)
        self.assertEqual((self.db.calls, self.executed), (0, []))

    async def test_action_outside_grant_is_denied_and_context_has_no_roles(self):
        result = await self.call(self.plain, "issue_refund",
                                 {"order_id": "ORD-1", "amount_usd": 5.0}, "n1")
        self.assertEqual(result.status, PipelineStatus.DENIED)
        self.assertIn("outside grant scope", result.error)
        self.assertEqual((self.db.calls, self.executed), (0, []))
        self.assertNotIn("roles", {f.name for f in dataclasses.fields(ExecutionContext)})
        with self.assertRaises(TypeError):
            ExecutionContext(request_id="r", grant_id="g", agent_id="a", principal_id="p",
                             task_id="t", tenant_id="x", actions=frozenset({"*"}),
                             resources=frozenset({"*"}), trace_id="t")

    async def test_request_must_match_the_tool_it_invokes(self):
        args = {"order_id": "ORD-1", "amount_usd": 5.0}
        result = await self.call(self.worker, "issue_refund", args, "n1",
                                 action="order.read")
        self.assertEqual(result.status, PipelineStatus.DENIED)
        self.assertEqual((self.db.calls, self.executed), (0, []))

    async def test_arguments_must_match_the_authorized_request_hash(self):
        request = self.request(self.worker, "get_order", {"order_id": "ORD-1"}, "n1")
        result = await self.pipeline.dispatch(
            request, authenticated_agent_id="worker", tool_name="get_order",
            raw_args={"order_id": "ORD-2"})
        self.assertEqual(result.status, PipelineStatus.DENIED)
        self.assertEqual(self.executed, [])

    async def test_schema_rejects_injected_fields_before_ownership(self):
        args = {"order_id": "ORD-1", "tenant_id": "tenant-b"}
        result = await self.call(self.worker, "get_order", args, "n1")
        self.assertEqual(result.status, PipelineStatus.ERROR)
        self.assertEqual((self.db.calls, self.executed), (0, []))

    async def test_tenant_isolation_denies_other_tenants_resources(self):
        result = await self.call(self.worker, "get_order", {"order_id": "ORD-2"}, "n1")
        self.assertEqual(result.status, PipelineStatus.DENIED)
        self.assertIn("tenant scope", result.error)
        self.assertEqual(self.executed, [])

    # ---------------------------- 2. empty or altered pipeline fails closed

    def test_registration_and_construction_are_fail_closed(self):
        registry = ToolRegistry()
        with self.assertRaises(TypeError):  # ownership policy cannot be omitted
            registry.register(name="x", action="a", resource="r", input_model=self.OrderArgs,
                              base_risk=RiskTier.LOW)
        class Lax(BaseModel):
            pass
        with self.assertRaisesRegex(ValueError, "extra='forbid'"):
            registry.register(name="x", action="a", resource="r", input_model=Lax,
                              base_risk=RiskTier.LOW, ownership=OWNERSHIP_NOT_APPLICABLE)
        with self.assertRaises(RuntimeError):  # frozen once a pipeline adopts it
            self.registry.register(name="late", action="a", resource="r",
                                   input_model=self.OrderArgs, base_risk=RiskTier.LOW,
                                   ownership=OWNERSHIP_NOT_APPLICABLE)
        with self.assertRaises(TypeError):  # no tenant resolver
            GuardedPipeline(aix=self.aix, registry=self.registry, db_factory=lambda: self.db)
        with self.assertRaises(ValueError):
            GuardedPipeline(aix=self.aix, registry=self.registry, db_factory=None,
                            tenant_resolver=lambda g: g.principal_id)
        with self.assertRaises(TypeError):
            GuardedPipeline(aix=object(), registry=self.registry, db_factory=lambda: self.db,
                            tenant_resolver=lambda g: g.principal_id)

    async def test_empty_removed_noop_or_reordered_stages_deny_without_executing(self):
        async def noop(run):
            return None

        def variants(original):
            stages = list(original)
            removed = tuple(stages[:3] + stages[4:])
            noop_ownership = tuple(stages[:3] + [noop] + stages[4:])
            reordered = tuple(stages[:2] + [stages[3], stages[2]] + stages[4:])
            return {"empty": (), "removed": removed, "noop": noop_ownership,
                    "reordered": reordered}

        for name, stages in variants(self.pipeline._stages).items():
            with self.subTest(variant=name):
                pipeline = self.make_pipeline()
                pipeline._stages = stages
                result = await self.call(self.worker, "get_order", {"order_id": "ORD-1"},
                                         "alt-" + name, pipeline=pipeline)
                self.assertEqual(result.status, PipelineStatus.DENIED)
                self.assertEqual(self.executed, [])

    async def test_audit_outage_before_execution_blocks_the_tool(self):
        with mock.patch.object(self.aix, "record_enforcement_event",
                               side_effect=RuntimeError("audit down")):
            result = await self.call(self.worker, "get_order", {"order_id": "ORD-1"}, "n1")
        self.assertEqual(result.status, PipelineStatus.DENIED)
        self.assertFalse(result.audit_complete)
        self.assertEqual(self.executed, [])

    async def test_same_request_dispatched_concurrently_executes_once(self):
        args = {"order_id": "ORD-1"}
        request = self.request(self.worker, "get_order", args, "dup")
        results = await asyncio.gather(*[
            self.pipeline.dispatch(request, authenticated_agent_id="worker",
                                   tool_name="get_order", raw_args=args) for _ in range(2)])
        self.assertCountEqual([r.status for r in results],
                              [PipelineStatus.ALLOWED, PipelineStatus.DENIED])
        self.assertEqual(len(self.executed), 1)

    # ------------------------------------------------ 3. risk and approval

    async def test_high_risk_needs_independent_approval_and_is_single_use(self):
        ticket_id, args = await self.pending_refund("p1")
        self.assertEqual(self.executed, [])
        decided = self.decide(ticket_id, True, self.reviewer1, "d1")
        self.assertEqual(decided.status, TicketStatus.APPROVED)
        first = await self.call(self.worker, "issue_refund", args, "p2")
        self.assertEqual(first.status, PipelineStatus.ALLOWED, first.error)
        again = await self.call(self.worker, "issue_refund", args, "p3")
        self.assertEqual(again.status, PipelineStatus.PENDING_APPROVAL)
        self.assertNotEqual(again.approval_ticket_id, ticket_id)
        self.assertEqual(len(self.executed), 1)
        self.assertTrue(self.aix.verify_audit_chain())

    async def test_tampered_arguments_do_not_ride_on_an_existing_approval(self):
        ticket_id, args = await self.pending_refund("p1")
        self.decide(ticket_id, True, self.reviewer1, "d1")
        tampered = await self.call(self.worker, "issue_refund",
                                   {"order_id": "ORD-1", "amount_usd": 9000.0}, "p2")
        self.assertEqual(tampered.status, PipelineStatus.PENDING_APPROVAL)
        self.assertNotEqual(tampered.approval_ticket_id, ticket_id)
        self.assertEqual(self.executed, [])

    async def test_rejected_approval_denies_retries(self):
        ticket_id, args = await self.pending_refund("p1")
        self.decide(ticket_id, False, self.reviewer1, "d1")
        retry = await self.call(self.worker, "issue_refund", args, "p2")
        self.assertEqual(retry.status, PipelineStatus.DENIED)
        self.assertEqual(self.executed, [])

    async def test_approval_expires_with_the_kernel_clock(self):
        ticket_id, args = await self.pending_refund("p1")
        self.decide(ticket_id, True, self.reviewer1, "d1")
        self.clock.value += timedelta(seconds=901)
        retry = await self.call(self.worker, "issue_refund", args, "p2")
        self.assertEqual(retry.status, PipelineStatus.PENDING_APPROVAL)
        self.assertNotEqual(retry.approval_ticket_id, ticket_id)
        self.assertEqual(self.executed, [])

    async def test_gated_risk_without_an_approval_service_is_denied(self):
        pipeline = self.make_pipeline(approvals=False)
        result = await self.call(self.worker, "issue_refund",
                                 {"order_id": "ORD-1", "amount_usd": 500.0}, "n1",
                                 pipeline=pipeline)
        self.assertEqual(result.status, PipelineStatus.DENIED)
        self.assertEqual(self.executed, [])

    async def test_unevaluable_dynamic_risk_is_treated_as_critical(self):
        result = await self.call(self.worker, "flaky_risk", {"order_id": "ORD-1"}, "n1")
        self.assertEqual(result.status, PipelineStatus.PENDING_APPROVAL)
        self.assertEqual(self.executed, [])

    # --------------------- 3b. reviewer independence and atomic decisions

    async def test_reviewer_must_be_authorized_independent_and_bound_to_the_verdict(self):
        ticket_id, _ = await self.pending_refund("p1")
        puppet = self.child(self.worker, "puppet", "puppet-task", {"approval.decide"},
                            {APPROVALS}, 10)
        cases = {
            "requester approves itself": (self.worker, "independent"),
            "requester's delegate approves": (puppet, "independent"),
            "sibling under a shared orchestrator": (self.sibling, "independent"),
            "no approval capability": (self.plain, "outside grant scope"),
        }
        for index, (label, (reviewer, reason)) in enumerate(cases.items()):
            with self.subTest(label):
                with self.assertRaisesRegex(Denied, reason):
                    self.decide(ticket_id, True, reviewer, f"bad-{index}")
                self.assertEqual(self.store.get(ticket_id, self.clock()).status,
                                 TicketStatus.PENDING)
        with self.subTest("verdict not bound to the request"):
            with self.assertRaisesRegex(Denied, "not bound"):
                self.decide(ticket_id, True, self.reviewer1, "bad-bind", approved_in_request=False)
        self.assertIn("enforcement_approval_denied", self.events())
        decided = self.decide(ticket_id, True, self.reviewer1, "good")
        self.assertEqual((decided.status, decided.reviewer_agent_id),
                         (TicketStatus.APPROVED, "reviewer-1"))

    async def test_competing_decisions_are_atomic(self):
        for round_number in range(5):
            ticket_id, args = await self.pending_refund(f"p{round_number}", 200.0 + round_number)
            barrier = Barrier(2)

            def attempt(reviewer, approved):
                barrier.wait()
                try:
                    return self.decide(ticket_id, approved, reviewer,
                                       f"race-{round_number}-{reviewer.agent_id}").status
                except ApprovalConflict:
                    return "conflict"

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(lambda a: attempt(*a), (
                    (self.reviewer1, True), (self.reviewer2, False))))
            self.assertEqual(sum(1 for o in outcomes if o == "conflict"), 1, outcomes)
            final = self.store.get(ticket_id, self.clock()).status
            self.assertIn(final, (TicketStatus.APPROVED, TicketStatus.REJECTED))
            self.assertIn(final, outcomes)
            retry = await self.call(self.worker, "issue_refund", args, f"r{round_number}")
            expected = (PipelineStatus.ALLOWED if final is TicketStatus.APPROVED
                        else PipelineStatus.DENIED)
            self.assertEqual(retry.status, expected, retry.error)

    # ---------------------------------------- budget, timeouts, error hygiene

    async def test_tool_budget_cost_is_charged_to_the_delegation_chain(self):
        tight = self.child(self.root, "tight", "tight-task", {"order.refund"}, {"orders"}, 10)
        args = {"order_id": "ORD-1", "amount_usd": 10.0}
        statuses = [(await self.call(tight, "issue_refund", args, f"b{i}")).status
                    for i in range(3)]
        self.assertEqual(statuses, [PipelineStatus.ALLOWED, PipelineStatus.ALLOWED,
                                    PipelineStatus.DENIED])
        self.assertEqual(len(self.executed), 2)

    async def test_timeouts_and_handler_errors_are_audited_without_leaking_detail(self):
        slow = await self.call(self.worker, "slow", {"order_id": "ORD-1"}, "n1")
        boom = await self.call(self.worker, "boom", {"order_id": "ORD-1"}, "n2")
        self.assertEqual((slow.status, boom.status), (PipelineStatus.ERROR, PipelineStatus.ERROR))
        self.assertIn("timed out", slow.error)
        self.assertNotIn("secret", boom.error)
        self.assertEqual(self.events().count("enforcement_execution_failed"), 2)


if __name__ == "__main__":
    unittest.main()

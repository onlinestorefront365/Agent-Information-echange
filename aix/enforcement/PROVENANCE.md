# Provenance: Quik agent-tool-middleware

- Source repository: `onlinestorefront365/Quik` (public), preserved unchanged.
- Source commit: `c46f44ca108e717e11d73b9451fc5e57a4bccacf` ("Add files via upload").
- Source artifact: `agent-tool-middleware.zip`, sha256 `4a7e9e07596ae803109449a2e76a0d9e012c65307d530722ba867959c79a49ab`.
- The archive carries no license file. The repository is hosted under the same GitHub account as AIX.
- Quik's own tests were not run. The adapted behavior is covered by `tests/test_enforcement.py`.

Files are adapted, not copied, because Quik's trust model (ambient roles, in-process counters, caller-configured middleware) conflicts with AIX invariants. Hashes are the first 16 hex characters of each original file's sha256.

## Adapted

| Quik file (in the archive, under `src/agent_tool_middleware/`) | sha256 prefix | AIX file | Adaptation |
|---|---|---|---|
| `models.py` (`ExecutionContext`, `RiskTier`) | 8c8d3d91ad272105 | `context.py`, `registry.py` | Context is built only from a verified AIX grant. `roles` and `max_tool_calls` removed. |
| `registry.py` | 67ef4f7f8f501b68 | `registry.py` | `required_permission` replaced by AIX action and resource. Ownership policy and base risk mandatory. Extra fields must be forbidden. Registry freezes at pipeline start. |
| `dispatcher.py`, `middleware.py` (Schema, Risk gate) | 348a1d0918468f0c, bf96628d0aa4d3c0 | `pipeline.py` | Fixed stage order with no caller-supplied list. A stage-completion check guards the handler. Unevaluable risk is CRITICAL. Audit is required before execution. |
| `abac.py` | c7595ff2e692e0b2 | `pipeline.py` (ownership stage) | Guard receives the grant-derived context. A tool with no guard is rejected at registration instead of skipped. Guard errors deny. |
| `approvals.py`, `redis_approvals.py` | db98c979991048b4, 8ab7b98737fca59c | `approvals.py` | Payload hash also binds grant, agent, principal, task. Deciding is an AIX-authorized `approval.decide` operation with lineage-based reviewer independence and an atomic compare-and-set. Expiry uses the kernel clock. |

## Deliberately not imported

| Quik component | Reason |
|---|---|
| `rbac.py`, `RBACMiddleware` | Ambient role permissions (including `"*"`) would grant authority outside AIX grants. |
| `AuditAndBudgetMiddleware` | Per-process in-memory counters and print-based audit. Replaced by kernel budget accounting across ancestor grants and the tamper-evident audit chain. |
| `webhooks.py` | One shared HMAC secret, `reviewer_id` taken from the request body, no timestamp or nonce, and a non-atomic read-then-write decision. A transport must authenticate the reviewer and call `ApprovalService.decide`. |
| `RedisApprovalStore` | Not imported in this slice. A distributed store must preserve the atomic decide and consume semantics of `InMemoryApprovalStore`. Quik's Lua consume script is the reference. |
| `InMemoryApprovalStore` (Quik) | Replaced by an in-memory store with TTL, atomic decide, and atomic consume. Development and test use only. |

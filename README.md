# AIX: Agent Information Exchange

**AIX is infrastructure for agents to discover, communicate, delegate, exchange information, and coordinate work under enforceable Zero-Trust conditions.**

AIX does not make trust a feature that agents are expected to implement correctly. Zero Trust is a condition imposed by the architecture and enforced at every boundary.

> **Trust is never inherited. Authority is never assumed. Every operation is independently authorized.**

An agent's identity, reputation, claimed capabilities, prior successful behavior, ownership, or position in a delegation chain must never grant implicit access or authority.

## 1. Architectural objective

AIX provides a controlled exchange layer between independently operated agents and services. It enables collaboration without requiring participants to trust one another.

The system must remain secure when an agent is:
- compromised, deceptive, mistaken, or operating with stale information;
- impersonating another agent or misrepresenting its capabilities;
- acting outside the scope of its assignment;
- replaying an old request or reusing an expired authorization;
- delegating work to an untrusted or newly encountered agent;
- returning fabricated, incomplete, or manipulated results.

The architecture assumes that any agent, message, tool, result, credential, or delegated participant may be untrusted.

## 2. The central enforcement rule

**No agent-to-agent request is executable merely because it was sent by an authenticated agent.**

Authentication answers *who or what presented this identity*. It does not answer:
- whether this operation is allowed;
- whether the requested resource is in scope;
- whether the requester has authority to act for the principal;
- whether the delegation is still valid;
- whether the request is within its time, budget, and risk limits.

Those decisions belong to AIX enforcement infrastructure, not to the requesting agent's judgment.

Every protected operation must pass through a policy enforcement point that evaluates a verifiable authorization context. Direct agent-to-agent execution paths that bypass enforcement are prohibited.

## 3. Reference architecture

Separate the **control plane** from the **execution plane**.

### Control plane

Responsible for issuing, constraining, and verifying authority:
- **Identity service:** establishes cryptographically verifiable agent and principal identities.
- **Policy decision point (PDP):** evaluates policy for each requested operation.
- **Policy enforcement point (PEP):** blocks or permits the operation and mediates access to resources.
- **Delegation service:** creates attenuated, bounded delegation grants.
- **Lineage and provenance service:** records task ancestry, delegation events, and evidence references.
- **Temporal authority service:** evaluates expiry, deadlines, validity windows, revocation, and ordering.
- **Audit service:** records signed, append-only security events.
- **Capability registry:** publishes descriptive capability claims. Registry entries are discovery data, never grants of authority.

### Execution plane

Carries out work only after control-plane authorization:
- agent runtimes and isolated workloads;
- message and task transport;
- tool, API, data, and resource gateways;
- result handling and evidence storage;
- sandboxing, quotas, and resource controls.

Execution components must not be able to grant themselves authority by changing local state or asserting policy decisions.

## 4. Two linked chains: task lineage and temporal lineage

Every delegated task carries two linked histories. Neither is optional.

### 4.1 Task chain

The task chain answers: **What work is being performed, who assigned it, and from which authorized parent task does it descend?**

Each task record should identify:
- globally unique task ID;
- parent task ID, if delegated;
- originating principal and initiating agent;
- current responsible agent;
- task objective and permitted operations;
- resource, data, and tool scope;
- constraints, budget, and risk ceiling;
- input and output references;
- delegation and completion status.

A child task cannot expand the authority of its parent. Delegation may preserve or reduce scope, never enlarge it.

### 4.2 Temporal chain

The temporal chain answers: **When was authority created, when was it valid, what events preceded it, and is it still valid now?**

Each authorization and delegation event should include:
- issuance time and trusted clock source;
- not-before and expiry time;
- deadline or execution window, where applicable;
- parent authorization/event reference;
- monotonic sequence or ordering evidence;
- revocation status and revocation-check reference;
- nonce or unique request identifier to prevent replay.

The temporal chain is not merely a timestamp attached to a task. It establishes the validity and ordering of authority over time. A valid task with expired authority is not executable.

### 4.3 Delegator responsibility

The delegating agent is responsible for constructing a complete child-task envelope before delegation. It must map:
1. the exact work being delegated;
2. the authority required to perform that work;
3. the task-chain parent and relevant provenance;
4. the temporal window in which the work may occur;
5. the applicable budget, risk, and resource limits;
6. the conditions under which the task must stop or be revoked.

The delegate does not inherit the delegator's general permissions. It receives only a new, explicit, attenuated grant for the child task.


### 4.4 Human-led orchestration and recursive delegation

The human is the top-level orchestrator and ultimate source of delegated authority. AIX governs the agent network under human direction; it does not sit above the human or create a permanent agent boss hierarchy.

Under the human orchestrator, task ownership is dynamic. Any agent that accepts responsibility for a task may decompose it and delegate its own subtasks. Child delegates may recursively delegate in turn. There is no fixed architectural maximum for the number of child delegates or the depth of the delegation graph. Operational safeguards may protect finite resources, but must not impose an arbitrary fixed fan-out or depth ceiling.

Every child grant must be explicit, verifiable, attenuated, task-scoped, time-bounded, and revocable. A delegate may pass on only the objective, capabilities, resource scopes, budget, and validity window it actually holds. Delegation is default-deny: the owner-to-AIX root grant must explicitly include `delegate`, and each child receives that capability only when its parent explicitly includes it in the attenuated child grant. A task whose grant lacks `delegate` is non-delegable. Delegation creates accountability for assigned work, not permanent rank or additional authority. Revocation of an ancestor grant contains all descendant authority derived from it.

### 4.5 Delegated tool and repository operations

Agents should be able to use GitHub and other permissible connected tools to complete assigned work when their grants authorize the exact operation and resource. GitHub operations may include repository and branch inspection, scoped branch and commit creation, opening and updating pull requests, issue operations, comments, and review requests.

These operations require distinct capabilities scoped to the provider, repository or resource, operation, and relevant branch. Opening or updating a pull request does not imply permission to approve or merge it. Pull-request merging is a separate high-impact capability, `repository.pull_request.merge`, governed by merge-policy.md and independently evaluated for each exact PR and head SHA. Tool connectivity or possession of credentials is never authority.

The same action-level permission model applies to other integrations. Existing project prohibitions remain in force, including no GitHub Actions and no deployment, package publication, secret or credential changes, destructive or administrative operations, or potentially billable actions without the required explicit owner authorization.

## 4.6 Reconciliation and architectural change control

Reconciliation is a governing requirement of AIX. Every material rule must have a clear source of authority, status, scope, and canonical location. Conflicting decisions, duplicated specifications, and implementation drift must be identified, contained, formally resolved, and verified rather than silently interpreted by agents. The process and source precedence are defined in [reconciliation-policy.md](reconciliation-policy.md), with binding project decisions recorded in [decisions.md](decisions.md).

Delegation is an explicit capability, not an assumed property of task ownership. It is default-deny and must be present in the root grant and explicitly passed through each child grant. Recursive delegation has no fixed architectural depth or fan-out limit, but each delegation link must be authorized and aggregate budgets must be enforced. Executing agents cannot authorize or enforce their own protected operations.

## 5. Authorization envelope

Every protected request should carry or reference a verifiable authorization envelope. At minimum, it binds:

| Field | Purpose |
|---|---|
| Request ID / nonce | Uniqueness and replay resistance |
| Requesting agent identity | Cryptographically verifiable caller |
| Principal / authority source | Who authorized the work |
| Task ID and parent task ID | Task-chain lineage |
| Delegation grant ID | Exact delegated authority |
| Action and target resource | What operation is requested, and on what |
| Scope and constraints | Allowed data, tools, methods, and boundaries |
| Budget and risk ceiling | Resource and impact limits |
| Issued-at / not-before / expiry | Temporal validity |
| Policy version | Policy used to evaluate the request |
| Evidence references | Relevant provenance and input integrity |
| Signature or authenticated binding | Tamper detection and issuer verification |

The envelope is evidence for an authorization decision, not a self-authenticating permission slip. The PEP must independently validate it against current policy, revocation state, and resource state.

## 6. Mandatory enforcement mechanisms

These are architectural controls, not optional agent capabilities.

1. **Default deny:** every protected action is denied unless an explicit policy decision permits that exact action, target, scope, and context.
2. **Mediated access:** all protected tool, data, API, and agent execution paths pass through enforcement points. No bypass route is trusted.
3. **Short-lived, attenuated grants:** delegated authority is scoped to the child task, limited in time and resources, and cannot exceed its parent grant.
4. **Continuous validity checks:** authorization is checked at execution time, not only when a task is created. Expiry, revocation, policy changes, and resource changes can invalidate a previously approved request.
5. **Cryptographic binding and replay resistance:** identities, grants, requests, and lineage events are bound to verifiable signatures or authenticated channels, unique identifiers, and freshness controls.
6. **Isolation and containment:** agents execute with least privilege in isolated contexts. Quotas, network restrictions, filesystem boundaries, and tool gateways constrain blast radius.
7. **Auditable provenance:** security-relevant events are tamper-evident and linked to both task and temporal lineage.
8. **No trust by reputation:** reputation, history, ratings, successful prior tasks, and registry claims may inform discovery or risk analysis, but never substitute for authorization.

## 7. Delegation protocol

A secure delegation follows this sequence:

1. **Define:** parent agent expresses the child objective, required inputs, outputs, and completion criteria.
2. **Constrain:** parent computes the minimum required action/resource scope, budget, risk ceiling, and temporal window.
3. **Request:** parent submits the proposed delegation to the AIX delegation service.
4. **Authorize:** the PDP evaluates the parent grant, policy, principal authority, child scope, target agent, resource sensitivity, and current temporal state.
5. **Issue:** if permitted, the delegation service issues a signed, unique, short-lived child grant linked to the parent task and authorization.
6. **Accept:** delegate authenticates, validates the grant, and acknowledges the exact scope and constraints. Acceptance does not expand authority.
7. **Execute:** each protected operation is mediated by a PEP and independently authorized.
8. **Record:** task events, authorization decisions, tool calls, evidence references, and outputs are appended to lineage.
9. **Close or revoke:** completion, expiry, cancellation, policy change, or detected compromise closes or revokes the grant and its descendants as policy requires.

If any required lineage, time, identity, signature, policy, or revocation evidence is unavailable or invalid, the safe outcome is **deny**.

## 8. Revocation and descendant containment

Revocation must propagate through the delegation graph.

When a parent grant is revoked, expired, or invalidated, AIX must identify descendant grants and prevent further execution under authority derived from that parent. The system must not rely on each descendant agent voluntarily stopping.

Revocation design must account for:
- active and queued tasks;
- cached credentials and authorization decisions;
- in-flight tool calls;
- disconnected agents that reconnect later;
- delegated descendants several levels deep.

For operations that cannot be rolled back, AIX should support cancellation where possible and record the point at which containment became effective.

## 9. Information exchange and provenance

AIX must distinguish **information** from **authority**.

An agent may exchange claims, plans, files, results, and capability descriptions. Receiving information does not make it trusted or executable.

For exchanged information, preserve where practical:
- originating identity and signature;
- source and collection time;
- transformations and intermediate agents;
- task and delegation references;
- integrity hashes for artifacts;
- validation status and known limitations.

Downstream agents should be able to inspect provenance without treating the source's reputation as proof of correctness. Content validation and authorization remain separate decisions.

## 10. Failure behavior

Security-critical uncertainty must fail closed.

| Condition | Required behavior |
|---|---|
| Identity cannot be verified | Deny |
| Grant missing, malformed, or incorrectly signed | Deny |
| Task ancestry is incomplete or inconsistent | Deny |
| Grant is not yet valid or has expired | Deny |
| Parent or ancestor grant is revoked | Deny and contain descendants |
| Requested action exceeds delegated scope | Deny |
| Policy decision service is unavailable | Deny protected operation |
| Replay or duplicate request detected | Reject or safely deduplicate |
| Audit/lineage evidence cannot be committed | Do not proceed where audit is a required control |
| Delegate returns unverifiable output | Mark unverified; do not promote it to trusted evidence |

Availability trade-offs must be explicit. AIX must not silently convert an authorization outage into implicit permission.

## 11. Implementation sequence

Build the enforcement foundation before adding convenience features.

### Phase 1: Security kernel
- Define canonical identity, task, delegation, authorization, and event schemas.
- Implement identity verification and signed authorization envelopes.
- Implement PDP/PEP with default-deny behavior.
- Put all protected resource access behind mediated gateways.
- Add policy versioning and decision records.

### Phase 2: Delegation and lineage
- Implement parent/child task graph.
- Implement attenuated, short-lived delegation grants.
- Bind task events to temporal ordering and validity.
- Implement expiry, revocation, and descendant containment.
- Add append-only, tamper-evident audit records.

### Phase 3: Agent exchange
- Add agent discovery and capability descriptions.
- Add authenticated messaging and artifact exchange.
- Attach provenance to exchanged results.
- Keep discovery, reputation, and capability claims separate from authorization.

### Phase 4: Hardening and interoperability
- Add isolation profiles, quotas, and risk ceilings.
- Add conformance tests and adversarial integration tests.
- Define protocol versioning and compatibility rules.
- Test multi-hop delegation, disconnected agents, clock skew, retries, and partial failures.

## 12. Required conformance tests

An implementation is not Zero-Trust compliant merely because its documentation says so. It must demonstrate enforcement.

At minimum, automated tests must prove that:
- a known and reputable agent is denied without a current grant;
- an authenticated agent cannot access an out-of-scope resource;
- a child grant cannot exceed its parent grant;
- a delegate cannot create valid authority by self-assertion;
- expired, not-yet-valid, and revoked grants are denied;
- revoking a parent blocks descendant execution;
- replaying a previously valid request is rejected or safely deduplicated;
- changing task ancestry or authorization fields invalidates the signature/binding;
- policy changes are applied at the next protected operation;
- an unavailable PDP or revocation service does not produce allow;
- a direct path around a PEP is technically blocked;
- unverified agent output is not automatically treated as trusted input.

Tests must include malicious, compromised, buggy, and merely stale agents. The goal is to prove that a bad participant cannot obtain more authority than the infrastructure grants.

## 13. Design invariants

These invariants govern every AIX component and integration:

1. Identity is not authority.
2. Authentication is not authorization.
3. Capability claims are not permissions.
4. Reputation is not permission.
5. Delegation never increases authority.
6. Every child task retains a verifiable parent.
7. Every grant has bounded temporal validity.
8. Every protected operation is independently authorized.
9. Revocation applies to derived authority, including descendants.
10. No agent can authorize itself.
11. No protected execution path bypasses enforcement.
12. Missing security evidence results in denial, not assumption.

## 14. What AIX is, and is not

AIX is an **Agent Information Exchange**: an interoperable coordination and exchange infrastructure with Zero-Trust enforcement built into its architecture.

It is not:
- a trust-scoring system;
- a reputation-based permission network;
- a registry where listing a capability grants access;
- a protocol that depends on agents voluntarily obeying rules;
- a system where delegation transfers the delegator's unrestricted authority.

**The architectural test is simple:** if a malicious agent ignores every instruction, lies about every claim, and attempts every available path, the infrastructure must still prevent it from acting beyond explicitly granted, currently valid authority.


## 15. Reference enforcement kernel status

The `aix/` package and `tests/test_core.py` provide an executable reference kernel for a subset of these invariants. The implementation includes recursive attenuated delegation without a fixed depth/fan-out ceiling, trusted-clock validity checks, durable SQLite grant/revocation/nonce/budget state, host-registered execution handlers bound to action/resource/parameter digests, cryptographically verified root-authority credentials, descendant revocation, and HMAC-authenticated audit events.

Budget accounting is shared across the complete ancestor chain: each successful protected operation charges the configured host-side operation cost against every grant in that chain. It does not multiply the parent budget across children. This reference version uses integer budget units; production adapters must map provider cost and resource consumption into those units and reconcile actual charges.

The reference kernel is not a production-ready distributed security service. Its deployment requirements and remaining limitations are documented in [IMPLEMENTATION.md](IMPLEMENTATION.md). In particular, authenticated identities must be injected by trusted middleware, database writes and execution need a distributed transactional enforcement boundary, and audit checkpoints must be anchored outside the database.

GitHub Actions and workflow automation are prohibited by decision D-004. Tests are run manually; do not add workflow files or claim test success without recorded execution evidence.

# AIX + Quik Unified Refactor: Decisions

This file is the durable decision record for the AIX and Quik unification. It records decisions, their status, rationale, evidence, and consequences. It is not a substitute for source code, tests, or runtime enforcement.

## Decision protocol

- **Accepted** means explicitly approved by the project owner or established by an existing AIX invariant. Accepted decisions remain subject to the reconciliation and change-control process in reconciliation-policy.md.
- **Proposed** means a working direction that must not be treated as binding until reviewed.
- **Rejected** means considered and ruled out, with the reason recorded.
- **Superseded** means replaced by a later decision. Preserve the historical entry.
- Never silently change an accepted decision. Add a new entry that names the decision being changed.
- Every material decision must include its rationale, affected components, evidence, and follow-up work.
- Record unresolved conflicts as unresolved. Do not resolve them by assumption or by whichever implementation is easiest. Apply reconciliation-policy.md to identify authority, contain affected work, and update all dependent artifacts.

## Project objective

Unify the existing AIX architecture and Quik implementation into one coherent system. Refactor the whole where necessary, retaining useful behavior, security mechanisms, tests, and design intent. Do not preserve redundancy or incompatible assumptions merely because they already exist.

AIX is the governing architectural foundation. Quik is an existing implementation and source of capabilities to be examined, tested, adapted, and incorporated. Neither repository is presumed correct in every detail.

## Accepted architectural invariants

These are inherited from the AIX architecture in README.md and govern this refactor:

1. Identity is not authority. Authentication is not authorization.
2. Capability claims, reputation, ownership, and successful history never grant implicit permission.
3. Every protected operation is independently authorized at an enforcement point.
4. Delegation is explicit, attenuated, task-scoped, and time-bounded.
5. Task lineage and temporal lineage remain linked and verifiable.
6. Child authority cannot exceed parent authority.
7. Revocation must contain authority derived from revoked ancestors, including descendants.
8. Protected operations fail closed when required identity, policy, lineage, temporal, or revocation evidence is missing or invalid.
9. Information exchange and capability discovery do not themselves confer authority.
10. Execution components cannot grant themselves authority or bypass enforcement.
11. Security claims require executable tests and evidence. Documentation alone is not proof.

## Accepted project controls

- Keep the original Quik repository intact as a source and history reference.
- Keep AIX main untouched during the integration work.
- Work on the dedicated integration branch: integration/aix-quik-unification.
- AIX may merge eligible pull requests without a separate per-PR human approval when the originating owner-to-AIX task grant explicitly includes `repository.pull_request.merge` and scopes the repository and target branch. Each merge still receives an independent AIX policy decision and verification under merge-policy.md. This does not permit bypassing GitHub branch protections or exceeding the root grant.
- The project owner retains authority to define or change merge policy, protected-branch rules, and exceptional approvals.
- Do not create GitHub Actions or other CI workflows unless the project owner explicitly changes that instruction.
- Preserve useful existing behavior and tests unless evidence supports changing them.
- Do not claim a feature is implemented or secure until source inspection and relevant tests support that claim.
- The project owner retains final authority over architecture decisions, merge-policy changes, protected-branch rules, and changes to protected project boundaries. Routine eligible merges may be executed by AIX when the merge policy independently authorizes them.

## Bootstrap boundary

AIX does not yet fully enforce its own governance at runtime. Until that enforcement exists and is tested, this refactor uses a bootstrap control process: explicit human authorization, scoped agent assignments, isolated branches, reviewable diffs, and recorded evidence.

This bootstrap process must not be described as AIX-enforced Zero Trust. It is a temporary operational control used to build and validate the actual enforcement system.

## Initial proposed integration direction

Status: **Proposed; subject to source inspection and conformance tests.**

- Establish canonical AIX contracts for identity, principal authority, authorization requests and decisions, grants, task lineage, temporal validity, revocation, and audit events.
- Treat Quik middleware and dispatch as candidate execution-plane enforcement and routing components.
- Evaluate Quik registry, RBAC, ABAC, approvals, replay prevention, Redis state, and webhooks individually. Preserve, adapt, consolidate, or replace each only after inspecting its implementation and tests.
- Avoid parallel sources of security authority. AIX must define the governing authority model; components may provide policy evaluation or enforcement mechanisms under that model.
- Make every integration boundary explicit and testable.

## Initial implementation sequence

1. Inventory both repositories and all available source artifacts.
2. Extract and inspect the Quik archive without altering the original repository.
3. Map components, interfaces, tests, and security responsibilities.
4. Define shared contracts and record conflicts or gaps.
5. Integrate source into the AIX working tree while preserving provenance and original history.
6. Refactor incrementally, running focused tests after each meaningful change.
7. Run end-to-end and adversarial conformance tests.
8. Produce a reviewable pull request. AIX evaluates merge eligibility through merge-policy.md and may merge only after independent verification and policy authorization.

## Decision log

### D-001: AIX is the governing architecture for the unified system
- Status: Accepted.
- Rationale: The project owner directed that Quik be implemented within the AIX architecture.
- Consequence: Quik functionality must be evaluated against AIX invariants. Existing Quik behavior is not discarded automatically.

### D-002: Use one unified refactor rather than a preliminary rewrite plan that blocks implementation
- Status: Accepted.
- Rationale: The project owner chose to bring the projects together and resolve redundancy or conflict as implementation exposes it.
- Constraint: Changes remain traceable, tested, and reversible. Unresolved conflicts must be recorded rather than hidden.

### D-003: Preserve original repositories and isolate integration work
- Status: Accepted.
- Rationale: Preserve source history and make the integration reversible.
- Implementation: AIX integration branch integration/aix-quik-unification. Quik repository remains unchanged.

### D-004: No GitHub Actions
- Status: Accepted.
- Rationale: Explicit project-owner instruction.
- Consequence: Do not add workflow files. Use locally or manually run documented test commands unless this instruction is changed.

### D-005: Human approval remains the bootstrap authority
- Status: Accepted; clarified by D-010.
- Rationale: AIX governance is not yet fully enforced by runtime infrastructure.
- Consequence: Until the relevant AIX enforcement is implemented and independently verified, the owner's explicit root assignment and scoped authorization govern consequential work. This is bootstrap governance, not runtime-enforced Zero Trust. The root grant may authorize bounded downstream operations without a separate approval for each operation. Scope expansion, policy changes, protected-boundary changes, and actions excluded from the root grant still require owner authorization.

### D-006: AIX may merge its own eligible pull requests under policy control
- Status: Accepted.
- Rationale: The project owner explicitly directed that AIX be made capable of merging its own pull requests.
- Authority model: Merging is a separately protected capability (`repository.pull_request.merge`), not an automatic consequence of agent identity, task acceptance, repository write access, or PR authorship.
- Required controls: independent verification distinct from the authoring agent; exact head-SHA binding; base-branch allowlisting; required review and test evidence; no unresolved blocking review threads or merge conflicts; current task/delegation authority; unexpired grant; revocation check; default deny.
- Boundary: AIX must never bypass GitHub branch protection or required human review. Initial autonomous merge target is limited to `integration/aix-quik-unification`. Merging into `main`, changing repository protection, or expanding the allowlist requires explicit project-owner authorization.
- Implementation status: Policy specification only at this stage. The AIX runtime merge executor and enforcement are not yet implemented or tested.

### D-007: The root delegation authorizes bounded downstream execution, including merges
- Status: Accepted.
- Rationale: The project owner clarified that AIX is the first delegate and orchestrator. Once the owner delegates an objective to AIX, qualifying downstream operations within that umbrella authority should proceed without a separate human approval for each operation.
- Authority flow: Owner -> AIX root task -> attenuated child tasks. AIX retains the orchestration authority granted by the owner. Child agents receive only the subset explicitly delegated to them; their authority ends at their own task boundary and does not expand to the root task.
- Merge consequence: If the root task grant includes `repository.pull_request.merge` and explicitly scopes the repository and target branch, AIX may merge qualifying PRs without asking the owner again for each PR. AIX must still independently verify each exact PR and head SHA, check task and temporal lineage, revocation, review and test evidence, and enforce branch protections.
- Boundary: The existing instruction to keep AIX `main` untouched during this integration remains in force. AIX cannot infer permission to modify `main` from a general objective. The root grant must explicitly include any repository and target branch; child grants may only attenuate it.
- Implementation status: Delegation semantics and merge policy are documented; runtime enforcement remains to be implemented and tested.

### D-008: Task dependency, temporal lineage, and parallel execution are separate linked models
- Status: Accepted.
- Rationale: The project owner explicitly reiterated that AIX must distinguish its temporal framework from its parallel-execution framework to prevent conflicts during delegation and integration.
- Model: The task/dependency graph describes decomposition, responsibility, prerequisites, and completion dependencies. The temporal model describes validity windows, deadlines, event ordering, overlap, expiry, and revocation timing. The parallel-execution model determines which independently authorized tasks may safely run concurrently and how shared resources and outputs are reconciled.
- Delegation: The delegate accepting a task maps dependencies, determines what can run in parallel, establishes feasible temporal windows, and issues bounded subtasks. There is no permanently privileged central worker. AIX governs identity, authority, lineage, revocation, and audit; it does not turn scheduling into permission.
- Conflict prevention: Before dispatch, delegates identify overlapping file/resource scopes, incompatible interfaces, dependencies, stale evidence, and temporal collisions. Shared writes require explicit coordination. Conflicts must be recorded and reconciled, never silently overwritten.
- Implementation consequence: Do not collapse these models into one task tree or generic workflow status. Represent them separately and link them through stable task IDs and causal event references.
- Canonical specification: orchestration-model.md. Agents must consult it before designing delegation, scheduling, concurrent execution, or task integration.
- Required tests: concurrent independent tasks; dependency blocking; expiry and stale evidence; revocation during parallel work; overlapping writes; stale integration bases; child authority/expiry attenuation; duplicate or out-of-order events; and parent completion waiting only on required dependencies.

### D-009: Human-led orchestration with recursively delegable task ownership and scoped tool capabilities
- Status: Accepted.
- Rationale: The project owner clarified that the human is the top-level orchestrator, while agents under that direction must be able to own tasks and recursively delegate their own subtasks. The network must not become a permanent agent boss hierarchy.
- Delegation model: A delegate may create child tasks only when its own grant explicitly includes the `delegate` capability. Child delegates may recursively delegate only when that capability is explicitly passed through each attenuated grant. There is no fixed architectural maximum for child count or delegation depth. Operational safeguards may protect finite resources, but must not impose an arbitrary architectural fan-out or depth ceiling. Each child grant is explicit, attenuated, task-scoped, time-bounded, and revocable. Delegation is default-deny: a delegate may create child tasks only when its current grant explicitly includes `delegate`, and each child may subdelegate only when its own grant explicitly includes `delegate`. Absence of that capability makes the task non-delegable.
- Accountability: Task ownership is local to the accepted task. Coordination does not create permanent rank, and delegation never increases authority. The human remains the top-level orchestrator; AIX enforces the authority model under human direction.
- Tool capability model: Agents may use GitHub and other permissible integrations for actions such as repository/branch inspection, scoped branch and commit creation, opening/updating PRs, issue operations, comments, and review requests when their grants authorize the exact provider, resource, and operation. PR merge is a separate high-impact capability governed by merge-policy.md. Tool access alone never implies permission. Existing prohibitions on GitHub Actions, deployments, publishing, secrets, destructive, administrative, and billable operations remain unless explicitly changed by the owner.
- Implementation consequence: Update task/grant schemas, delegation runtime, policy evaluation, and conformance tests to support recursive delegation and action-level tool capabilities without fixed child-count or depth limits. Runtime implementation remains outstanding.

## Open decisions and questions

- What exact Quik source files and tests are inside agent-tool-middleware.zip?
- Which Quik security mechanisms are complete, tested, and safe under concurrency or distributed deployment?
- Which existing AIX implementation branch components should be incorporated, revised, or excluded? The open reference-kernel PR currently contains a GitHub Actions workflow and is not part of this integration branch.
- What are the canonical contracts and versioning rules for AIX authorization, delegation, task lineage, temporal lineage, revocation, and audit?
- What storage, signing, identity-provider, and distributed consistency mechanisms are required for production?
- What is the final repository layout after the source inventory?

Update this file whenever a decision is accepted, rejected, superseded, or materially changed.


### D-011: Owner-only merge authority during bootstrap
- Status: Accepted; current operational authority rule.
- Rationale: The project owner explicitly retained merge authority while allowing agents to perform scoped repository work and prepare pull requests. AIX runtime merge enforcement is not yet implemented and independently verified, so allowing agents to merge would create a gap between the documented future architecture and the actual enforcement available today.
- Operational rule: During bootstrap, only the project owner may merge any pull request. Agents may inspect repositories, create scoped task branches and commits, run authorized local/manual checks, request review, and open or update PRs. They must stop at PR handoff. No agent may merge, approve its own work as the sole verifier, force-push, update refs as a merge substitute, delete branches, or alter repository administration and protection settings.
- Relationship to prior decisions: D-006 and D-007 remain preserved as future architecture goals for AIX-controlled merging, but their autonomous-merge permission is inactive during bootstrap. This decision governs current operations and overrides any conflicting wording in agents.md or merge-policy.md until the project owner explicitly changes it.
- Scope: All AIX repository branches, including integration/aix-quik-unification; main remains outside agent write scope.
- Revisit condition: The owner may activate AIX merge authority only through a new explicit decision after the merge capability is implemented, independently verified, and protected by the required repository controls.
- Verification: Documentation and PR workflow only. This decision does not itself create GitHub branch protection or prove runtime enforcement.

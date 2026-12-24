# AIX Orchestration Model: Task, Temporal, and Parallel Coordination

Status: **Accepted architectural requirement for the AIX + Quik integration.**

## Purpose

AIX must coordinate delegated work without confusing task dependency, time, and concurrency. These are separate dimensions with explicit relationships. Do not collapse them into one task tree, one timeline, or one generic workflow status.

## 1. Three distinct models

### Task/dependency graph: what depends on what

The task graph represents decomposition, responsibility, prerequisites, and completion dependencies.

- A parent task defines an objective and acceptance criteria.
- A delegate decomposes the objective into subtasks.
- A receiving agent first evaluates whether the subtask is within its capabilities, skill set, available resources, and delegated permissives.
- The agent accepts only after it can make a feasible commitment. Acceptance establishes responsibility for that subtask, not additional authority.
- A task may depend on one or more other tasks. Dependencies determine which outputs are prerequisites for downstream work.
- Responsibility and provenance remain traceable through parent and child task identifiers.

The task graph answers: **What work exists, who accepted responsibility for it, and what must be completed before another task can proceed?**

### Temporal graph: when work is valid and when events occur

The temporal model records the time dimension independently of task dependencies.

It includes at least:

- assignment issue time;
- acceptance time and committed start/finish window;
- not-before and expiry boundaries;
- execution start, pause, resume, completion, and failure events;
- deadlines and dependency-ready times;
- overlapping execution intervals;
- authorization validity windows;
- revocation effective time and propagation;
- evidence and decision timestamps.

Temporal ordering must be explicit where causality or authorization depends on it. Wall-clock timestamps alone do not establish task dependency or prove that an event caused another event. Preserve causal/event references and parent-task lineage alongside timestamps.

The temporal model answers: **When was an assignment, authority, or result valid, and what happened before or after what?**

### Parallel execution graph: what may safely happen concurrently

The parallel model identifies tasks that may execute at the same time.

Tasks may run concurrently only when:
- each task has its own accepted assignment and independently valid authority;
- dependencies are satisfied;
- their resource and file scopes do not create unsafe write conflicts, or an explicit coordination mechanism handles the shared resource;
- neither task relies on uncommitted output from the other;
- concurrency does not violate ordering, rate, budget, or temporal constraints.

Parallelism is an execution strategy, not a source of authority. Two agents working simultaneously do not gain broader permissions, and a task being parallelizable does not make it dependency-free.

The parallel model answers: **Which authorized tasks can safely run at the same time, and what coordination is needed to combine their results?**

## 2. Delegate responsibilities

There is no permanently privileged central worker that owns every task. The agent accepting responsibility for a task becomes its delegate and coordinates that task's decomposition.

A delegate must:
1. inspect the objective, constraints, and acceptance criteria;
2. map dependencies and identify which subtasks can run in parallel;
3. establish realistic temporal windows and required sequencing;
4. publish bounded subtasks to suitable agents;
5. evaluate each response against the subtask's skill requirements and permissives;
6. record acceptance, commitment, progress, evidence, and completion;
7. reconcile results and resolve or escalate conflicts;
8. report completion to its parent delegate.

AIX supplies the governing identity, authorization, delegation, lineage, revocation, and audit controls. Delegates coordinate execution but cannot grant authority beyond the parent grant.

## 3. Conflict prevention and reconciliation

Before dispatch, a delegate must identify potential collisions across:
- files, modules, APIs, schemas, interfaces, and shared resources;
- overlapping edits or incompatible assumptions;
- dependency edges and ordering constraints;
- incompatible temporal windows or stale evidence;
- duplicate work and competing ownership;
- authority, repository, branch, and operation scopes.

Use explicit ownership or reservations for shared write scopes where needed. Prefer separate branches or isolated workspaces for concurrent code changes. A reservation coordinates resource use; it does not grant permission to access or modify that resource.

When conflicts occur:
- do not silently overwrite another task's work;
- preserve both task identities and their evidence;
- identify the exact conflicting artifacts or assumptions;
- determine whether the conflict is a dependency, temporal, resource, semantic, or authorization conflict;
- have the responsible delegate reconcile it, or escalate to the parent when outside its scope;
- record the resolution and any changed dependencies or schedule;
- revalidate affected work before integration.

## 4. Required task envelope additions

Every task assignment must include or reference:
- parent task ID and delegation grant ID;
- dependency task IDs and dependency conditions;
- accepted delegate and any child assignments;
- allowed resource/file/API scopes and shared-resource conflict strategy;
- not-before, expected execution window, deadline, and expiry;
- whether concurrent execution is allowed and with which task IDs;
- required predecessor events or evidence;
- completion event and acceptance evidence.

A child task may narrow these constraints but cannot widen its parent's authority, validity, or resource scope.

## 5. Integration and completion semantics

A task is not complete merely because its agent stopped working or returned a message.

A delegate marks a task complete only after its acceptance criteria are met and required evidence is validated. A parent task becomes dependency-ready only when its required child outputs have been accepted. Independent branches may complete in any order permitted by the dependency graph and temporal constraints.

Integration of concurrent outputs is itself a controlled task with explicit scope, ownership, verification, and authorization. It must detect stale base revisions and overlapping changes before applying them.

## 6. Zero-Trust invariants

- Task acceptance establishes responsibility, not trust or extra permission.
- Task lineage and temporal lineage are distinct but linked by stable IDs and event references.
- Parallel execution never bypasses per-operation authorization.
- Child authority is attenuated independently of scheduling decisions.
- A task's temporal validity cannot be extended by a child delegate.
- Revocation invalidates affected descendant authority and prevents later protected operations.
- Missing, inconsistent, stale, or unverifiable dependency/temporal evidence fails closed for protected operations.
- A delegate's coordination decisions cannot override AIX policy enforcement.

## 7. Implementation and conformance requirements

The implementation must represent and test task dependencies, temporal events, and parallel execution eligibility as separate concepts. Do not model all three as a single parent-child task chain.

Tests must cover:
- independent tasks executing concurrently;
- dependent tasks blocked until prerequisite evidence is accepted;
- overlapping time windows without dependency confusion;
- expired assignments and stale completion evidence;
- revocation during parallel execution;
- concurrent writes to overlapping resource scopes;
- conflicting outputs and stale integration bases;
- child delegation attempting to widen authority or extend expiry;
- out-of-order, duplicated, and replayed task events;
- parent completion waiting for all required dependencies, but not unrelated parallel tasks.

This model is the canonical reference for orchestration semantics. Other documents and code should link to it rather than duplicate or redefine these concepts.

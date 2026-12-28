# AIX Agent-Safe Development Pipeline

Status: **Accepted operating procedure for the current bootstrap phase.**

This document is the practical workflow for agents contributing to AIX. It operationalizes the architectural invariants in README.md, project decisions in decisions.md, the task/temporal/parallel model in orchestration-model.md, reconciliation rules in reconciliation-policy.md, and contributor rules in agents.md.

## 1. Non-negotiable boundary

The human project owner is the top-level orchestrator and sole merge authority during bootstrap.

Agents may perform authorized work on isolated task branches: inspect, plan, implement, test, commit, review, request review, and open or update pull requests. Agents must stop at PR handoff. **No agent may merge.**

Agents may not:
- write directly to main;
- merge any PR, including into the integration branch;
- force-push, rewrite shared history, delete branches, or move protected refs;
- change branch protection, rulesets, repository settings, collaborators, secrets, credentials, or GitHub Actions;
- add, enable, edit, or invoke workflow automation;
- change governance documents to expand their own authority;
- approve their own work as the sole verifier;
- deploy, publish packages, or perform potentially billable operations without explicit owner authorization.

Tool access is not authority. A task grant must authorize the exact provider, repository, branch, operation, and scope.

## 2. Task authorization before work

Every non-trivial task must have a recorded assignment with:
- unique task ID and parent task ID;
- delegator and exact delegate identity;
- objective and acceptance criteria;
- allowed repository, branch, paths, and operations;
- prohibited paths and operations;
- required inputs and dependencies;
- required evidence and deliverables;
- issued-at, not-before, expiry, status, and revocation condition.

A task without adequate scope is not permission to improvise. Ask the delegator to resolve missing authority before the affected operation.

Delegation is default-deny. Recursive delegation is allowed only when the current grant explicitly includes delegate and the child grant explicitly passes it onward. There is no fixed architectural depth or fan-out cap. Every child grant must attenuate task scope, actions, resources, budget, and time. Keep the task chain and temporal chain linked.

## 3. Branch and workspace isolation

- Use integration/aix-quik-unification as the base for integration work.
- Create one uniquely named branch per authorized work package, for example agent/TASK-123/short-description.
- Do not have multiple agents write to the same task branch. Parallel agents use separate branches and separate task IDs.
- Before editing, record the base branch and base commit SHA. If the base changes, inspect the delta and re-evaluate dependencies before integrating.
- Keep each branch narrowly scoped to one coherent objective. Do not bundle unrelated cleanup.
- Never target main for integration work. Do not change the base branch of an existing PR unless the owner explicitly authorizes that exact change.
- Do not force-push or rewrite a branch after review. If a correction is needed, add a new commit and invalidate prior review evidence.

## 4. Protected change classes

The following are governance- or security-sensitive and require explicit owner authorization in the task assignment before an agent edits them:

- README.md architectural invariants;
- decisions.md, agents.md, reconciliation-policy.md, merge-policy.md, and orchestration-model.md;
- authorization, identity, delegation, temporal validation, revocation, execution enforcement, audit, and repository-operation code under aix/;
- tests that define or weaken security acceptance criteria;
- packaging, dependency, build, or runtime configuration that changes the security boundary.

An agent must not modify a protected governance file merely because it found contradictory wording. It must identify the conflict, quote the affected rules, describe the impact, and request the owner decision. Once specifically authorized, changes must update the decision record and all dependent canonical documents together.

## 5. Implementation workflow

1. **Receive:** validate the assignment and its parent authority.
2. **Inspect:** read governing docs, relevant source, tests, history, and current branch state.
3. **Map:** identify task dependencies, temporal constraints, parallel work conflicts, overlapping files, and shared resources.
4. **Plan:** list intended files, behavior changes, acceptance tests, and risks before editing.
5. **Implement:** make the smallest coherent change within scope.
6. **Test:** run authorized local/manual tests. Add adversarial tests for security behavior. Never infer test success from a test file existing.
7. **Review:** inspect the complete diff, search for unintended changes, and request independent review for security-sensitive changes.
8. **Commit:** use clear, task-linked commit messages. Keep credentials and private data out of history.
9. **Open PR:** target integration/aix-quik-unification unless the owner explicitly authorizes another base. Include task IDs, base/head SHAs, summary, changed files, tests, evidence, risks, and rollback notes.
10. **Handoff:** report the PR URL and exact head SHA to the owner. Do not merge or imply that the PR is approved.

## 6. Verification evidence

Every PR must include:
- task ID and parent task ID;
- repository, base branch, head branch, base SHA, and head SHA;
- concise objective and implementation summary;
- complete changed-file list;
- commands actually executed, environment/interpreter versions, exit codes, and tested commit SHA;
- test coverage added or changed, including adversarial cases where applicable;
- independent review identity and findings, where required;
- known limitations, unresolved questions, and residual risks;
- rollback or revert approach.

If tests could not be run, state why and mark verification NOT RUN. If only some checks ran, report them individually. Never claim a check passed without actual output.

## 7. Manual verification only

GitHub Actions and workflow automation are prohibited by D-004. Do not add, enable, edit, or invoke repository workflows as part of this pipeline.

Run tests locally or in an explicitly authorized environment. Record exact commands and results. A PR status with no check is unknown, not passing. Do not create fake status checks or treat documentation as test evidence.

## 8. Pull-request and merge handoff

- Agents may open or update PRs only within their task grant.
- The PR author is not the sole verifier for security-sensitive changes.
- Review evidence is bound to the exact head SHA. A new commit invalidates review and test evidence tied to the previous SHA.
- The owner alone decides whether and when to merge.
- Agents must not call merge endpoints, update branch refs to simulate merges, force-push, delete branches, approve their own PR as a substitute for independent review, or bypass native GitHub controls.
- AIX's future merge capability remains inactive until the owner explicitly changes D-011 after the required runtime controls are implemented and independently verified.

## 9. Parallel and temporal coordination

Task dependencies, temporal validity, and parallel execution are distinct but linked models. Before parallel work:
- identify files, interfaces, and resources that overlap;
- assign separate branches and clear ownership for shared interfaces;
- define prerequisites and integration order;
- define validity windows and stale-evidence rules;
- serialize conflicting writes and coordinate integration points;
- re-check the base SHA and dependency state before opening the PR.

Do not impose an architectural depth or child-count limit on delegation. Use transparent, shared resource budgets and operational quotas instead. A task's completion does not erase its lineage or evidence.

## 10. Stop conditions

Stop the affected operation and report the blocker if:
- authority, identity, scope, parent task, or time validity is missing or inconsistent;
- a change touches a protected file without explicit owner authorization;
- a proposed change weakens an AIX invariant or expands an agent's own authority;
- a branch or PR targets main or another unauthorized base;
- another agent is editing the same branch or conflicting files without coordination;
- required tests, evidence, or independent review are missing;
- a request requires merge, force-push, deletion, branch protection changes, secrets, deployment, publication, or billing;
- source documents conflict and the owner decision is not recorded.

Do not route a prohibited operation through another agent. Block only the affected work; independent authorized work may continue.

## 11. Current enforcement limitation

This procedure is a bootstrap operating control, not proof that AIX runtime Zero Trust is enforcing GitHub permissions. The repository currently reports no rulesets and its listed branches are not protected. Therefore these rules are not yet technically enforced by GitHub branch settings. Agents must follow them, but the owner should separately configure native GitHub protections before relying on the repository to prevent a mistaken or compromised writer from updating protected refs.

Recommended owner-controlled repository safeguards:
- require pull requests for main and integration/aix-quik-unification;
- block force pushes and branch deletion;
- require owner approval before merge;
- dismiss stale approvals when new commits are pushed;
- restrict who can bypass protections;
- protect governance and security-sensitive changes with explicit owner review;
- keep Actions/workflow permissions disabled or restricted consistent with D-004.

Do not let an agent configure these administrative controls. The owner must inspect and apply them directly.

## 12. Completion definition

A task is complete only when its acceptance criteria are met, the relevant evidence is recorded, the PR is open against the authorized base, and the owner has received the handoff. **Opening a PR is not merging it.**

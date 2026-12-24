# AIX Reconciliation and Change-Control Policy

Status: **Accepted project-governance requirement.** This policy governs how architectural rules, decisions, specifications, implementation, and evidence remain consistent as AIX evolves.

## 1. Purpose

Reconciliation is a continuous architectural control, not a cleanup phase. AIX must not allow contradictory requirements, duplicated rules, stale decisions, or implementation drift to accumulate unnoticed.

A rule is not authoritative merely because it appears in a file, was repeated by an agent, or exists in code. Every material rule must have an identifiable source, status, scope, and relationship to other governing material.

## 2. Authority and source precedence

Use the following precedence, while respecting each source's proper scope:

1. **Project-owner direction and explicit project boundaries** govern project intent, authorization, and reserved decisions. Record material directions in `decisions.md`.
2. **AIX README architectural invariants** define the system-wide constitutional constraints. A lower-level document or implementation cannot weaken them.
3. **Accepted entries in `decisions.md`** record binding project choices, including choices that specialize or operationalize the README. A later decision changes an earlier one only when it explicitly identifies the earlier decision and records the replacement or amendment.
4. **Canonical domain specifications** define detailed behavior within their domain. `orchestration-model.md` is canonical for task, temporal, and parallel orchestration. `merge-policy.md` is canonical for pull-request merge authorization and execution. Other domain specifications must be identified as canonical in the decision record.
5. **`agents.md`** defines contributor operating procedures. It may explain how to follow architecture, but cannot create or override architectural authority.
6. **Schemas, source code, tests, and runtime behavior** are implementation artifacts and evidence. They do not silently redefine accepted requirements. A mismatch is implementation drift or an unresolved design conflict until formally reconciled.

This precedence is not permission to ignore contradictions. If two sources appear to conflict, identify the exact statements and their scopes, then resolve them using the decision process below. If precedence does not clearly settle the issue, mark it unresolved.

## 3. Required reconciliation record

For every material conflict or proposed architectural change, record:

- stable conflict or change ID;
- exact source locations and quoted or precisely summarized statements;
- affected decisions, specifications, schemas, code, tests, and integrations;
- conflict type: authority, semantic, scope, temporal, dependency, security, implementation, or terminology;
- security and operational impact, including failure paths;
- options considered and evidence for each;
- chosen resolution and rationale, or an explicit unresolved status;
- decisions amended, superseded, or preserved;
- required document, schema, code, and test changes;
- owner or role authorized to decide;
- verification evidence and remaining limitations.

Do not resolve a conflict merely by editing one side until the contradiction disappears. Preserve decision history.

## 4. Resolution workflow

1. **Detect:** identify the contradiction, duplication, ambiguity, or drift.
2. **Locate:** inspect all relevant authoritative documents, decisions, schemas, code, and tests. Do not rely on excerpts when the surrounding rule matters.
3. **Classify:** determine whether the issue is a true conflict, a difference in scope, an outdated rule, or a distinction that was not made explicit.
4. **Contain:** stop only the affected operation or change when safe authority cannot be established. Unrelated authorized work may continue.
5. **Propose:** present the exact conflict, consequences, options, and recommended resolution.
6. **Authorize:** obtain the decision from the role that owns that boundary. Agents may resolve implementation details within accepted architecture; they may not amend owner-reserved or system-wide invariants without authorization.
7. **Update:** amend the decision record and canonical specification first or in the same coherent change. Update derivative documentation and implementation references.
8. **Verify:** search for stale or contradictory wording, run relevant tests, and record actual evidence.
9. **Close:** mark the conflict resolved only when all required artifacts agree and the verification criteria are met. Otherwise retain an explicit open status.

## 5. Conflict handling without deadlock

A conflict must not trigger an indiscriminate halt of the entire project.

- Block the specific operation, interface, or dependent work whose safety or correctness relies on the unresolved rule.
- Continue independent work when its authority, inputs, and boundaries remain clear.
- Do not let an agent choose a convenient interpretation, silently widen scope, or ask another agent to perform a blocked action.
- Escalate to the nearest task owner, then to the parent owner, and ultimately to the project owner when the decision crosses that boundary.
- Record the blocker, decision needed, affected dependencies, and work that can safely continue.
- If no authorized decision-maker is available, preserve the unresolved status and fail closed for the affected protected operation.

## 6. Delegation and authority rules requiring explicit representation

Delegation is default-deny. The capability to perform a task does not imply the capability to delegate it.

- The owner-to-AIX root grant must explicitly include the `delegate` capability for AIX to create child grants.
- A child receives `delegate` only when its parent explicitly includes that capability in the child's attenuated grant.
- Recursive delegation is permitted at any depth only along a chain in which each grant explicitly carries `delegate`. No fixed architectural depth or fan-out limit is imposed.
- A task without `delegate` is non-delegable. Silence, task ownership, tool access, and prior delegation do not imply permission.
- Each child grant must narrow the parent's task, action/resource scope, time window, and budget. No child can create authority outside its parent grant.
- Finite resource safeguards may impose transparent quotas and deny work when exhausted. They must not silently truncate the delegation graph or multiply a parent's budget across children. Aggregate descendant consumption must be accounted against an enforceable shared or explicitly partitioned budget.
- Task orchestration, policy decision, and policy enforcement are distinct responsibilities. An executing or delegating agent cannot authorize its own protected operation. The PDP/PEP must be independently protected from the execution principal and must validate the grant and current state.

## 7. Merge-policy reconciliation

The following interpretation governs the existing accepted merge decisions:

- The owner must explicitly authorize the root objective and include `repository.pull_request.merge` plus the exact repository and target-branch scope before AIX may merge under that root grant.
- Once that capability is included, AIX does not need a separate owner approval for every qualifying PR. It must still make a fresh independent policy decision for each exact PR and head SHA.
- This does **not** waive any review required by GitHub branch protection, repository policy, or the accepted merge policy. “No per-PR owner approval” means no additional owner authorization solely because a new PR exists; it does not mean required human review may be bypassed.
- The author cannot be the sole verifier. Verifier independence must be enforced using identity and delegation/task lineage, not merely different display names.
- No policy or agent may bypass native branch protection, required reviews, or the current instruction to leave AIX `main` untouched.
- During bootstrap, explicit owner authorization remains the source of authority because AIX runtime enforcement is not yet proven. Documentation of a future autonomous merge path is not evidence that it is operational.

## 8. Documentation and implementation discipline

- Maintain one canonical definition for each domain rule. Other documents should link to it or summarize it without introducing alternate wording that changes meaning.
- Keep a decision's status visible: proposed, accepted, rejected, superseded, or unresolved.
- A new decision must identify affected earlier decisions and say whether each is preserved, amended, or superseded.
- When a canonical rule changes, search the repository for every derivative statement, schema, implementation, test, and example that may now be stale.
- Tests must encode security-critical rules where feasible. Documentation agreement without executable evidence is not implementation proof.
- Do not mark a requirement implemented because a specification or test stub exists.
- Do not use broad cleanup to conceal unresolved architecture. Preserve provenance and make changes reviewable.

## 9. Acceptance criteria

This policy is operating effectively only when:

- every material architectural rule has an identifiable authority and canonical location;
- conflicting accepted decisions are explicitly reconciled without erasing history;
- derivative documents do not redefine canonical rules;
- delegation permission is explicit at every link;
- resource limits do not silently become authority limits or multiply budgets;
- execution agents cannot act as their own authorization authority;
- unresolved conflicts block only affected work where safe isolation is possible;
- material changes include traceable tests and evidence;
- the repository can identify what is accepted, proposed, unresolved, implemented, and verified without conflating those states.

**Reconciliation is part of Zero-Trust governance:** no agent, document, decision, or implementation receives implicit authority to redefine the system.

# AIX Pull Request Merge Policy

Status: **Accepted future architecture specification; autonomous merge is disabled during the current bootstrap phase by D-011.**

## Purpose

AIX may eventually be capable of merging its own eligible pull requests. Merge authority is a distinct, high-impact capability. It is never implied by agent identity, reputation, repository write access, task acceptance, authorship, or prior successful merges. **Current bootstrap rule: only the project owner may merge. Agents must stop at PR handoff.**

The governing capability is:

`repository.pull_request.merge`

A merge is permitted only when the policy decision point authorizes the exact operation and the enforcement point executes that exact authorized operation.

## Authority separation

During the current bootstrap phase, the owner remains the exclusive merge authority. AIX is the first delegate and orchestrator for scoped work, but neither AIX nor child agents may merge. The future model in which AIX can merge under a root grant is inactive until the owner explicitly activates it under D-011. This avoids treating an unimplemented runtime policy as an operational permission.

Child agents receive attenuated child grants. Their authority ends at their assigned task boundary. They cannot use AIX's root grant directly or expand it. No agent, including AIX, may merge during bootstrap, even if a future grant schema contains a merge capability.

- **Authoring agent:** proposes changes and opens or updates a PR within its delegated scope.
- **Independent verifier:** reviews the diff, architecture impact, security implications, and evidence. The author cannot be the sole verifier.
- **Policy decision point (PDP):** evaluates the current task grant, delegation lineage, temporal validity, repository and branch scope, verification evidence, reviews, and revocation state.
- **Policy enforcement point (PEP):** performs the merge through GitHub's normal pull-request merge operation using the exact PR and head SHA authorized by the PDP.
- **Audit service:** records the decision and outcome with provenance.

No component may collapse these roles into an unreviewed self-approval path.

## Authorized repository collaboration operations

AIX should support a practical set of GitHub collaboration operations for agents whose task grants permit them. These include reading repositories, branches, issues, and pull requests; creating scoped branches and commits; opening pull requests; updating an authorized PR; adding comments; requesting review; and performing other explicitly granted issue or review operations.

Each operation is a distinct capability. A grant must bind the provider, repository, resource or PR where applicable, operation, and branch scope where relevant. Examples include `repository.branch.create`, `repository.commit.create`, `repository.pull_request.create`, `repository.pull_request.update`, `repository.pull_request.comment`, and `repository.pull_request.merge`. These names are capability identifiers for the architecture and must be reconciled with the eventual canonical authorization schema. Do not treat this illustrative list as evidence that the runtime already implements them.

Opening or updating a PR does not authorize approval or merge. Merge remains separately gated by this document. The same action-level permission model applies to other permissible connected tools and providers. Tool connectivity, credentials, or a broad write role do not grant authority. Deployment, package publication, secrets/credentials, repository administration, destructive actions, and billable operations remain subject to explicit owner authorization and existing project controls.

## Required merge request envelope

Every merge authorization request must bind at least:

- request ID and single-use nonce;
- authenticated AIX principal and acting agent;
- originating principal, parent task, child task, and delegation grant;
- repository identity;
- pull request number;
- exact source branch and target base branch;
- exact head commit SHA;
- requested merge method;
- independent verifier identity and decision;
- test/check evidence references and their subject commit SHA;
- review state and unresolved-thread state;
- policy version;
- issued-at, not-before, expiry, and revocation reference.

A change to the PR head, base, review state, verifier decision, test evidence, policy version, or relevant authorization invalidates the authorization. Re-evaluate from the beginning.

## Mandatory allow conditions

All conditions must be true. Otherwise deny.

1. The caller has a current, valid, task-scoped grant for `repository.pull_request.merge`, traceable through the child task to the originating owner-to-AIX root grant. The root grant must include this capability.
2. The repository and target base branch are explicitly within the repository and branch scope of the originating owner-to-AIX root grant and permitted by policy.
3. The PR is open, ready for review, and not a draft.
4. The PR head SHA exactly matches the SHA inspected by the independent verifier and covered by the test evidence.
5. The PR author is not the sole verifier. At least one separate authorized verifier has recorded an affirmative decision.
6. Required tests and checks have recorded results tied to the exact head SHA. Missing checks are not treated as passing.
7. No merge conflicts exist.
8. Required reviews are satisfied and no blocking review threads remain unresolved.
9. The requested merge method is permitted by repository policy.
10. The grant is not expired, revoked, replayed, or derived from a revoked ancestor.
11. The PDP and revocation service are available and return valid results.
12. GitHub's native branch protections and required reviews remain in force.

The policy is default-deny. A successful API call or possession of a GitHub token is not proof that AIX policy authorized the merge.

## Delegation boundary and rollout scope

For the current AIX + Quik integration, the authorized working scope is:

- Repository: `onlinestorefront365/Agent-Information-echange`
- Target branch: `integration/aix-quik-unification`

This follows the existing project instruction to leave AIX `main` untouched. The root owner-to-AIX task grant is the source of operational authority. Only the project owner may merge during bootstrap. Agents may open and update PRs within their assigned scope and must hand them to the owner. The future AIX merge lifecycle described elsewhere in this document is not active permission.

The following remain prohibited unless explicitly included in a new owner authorization or changed project boundary:

- merging into `main` while the current instruction to leave it untouched remains active;
- acting on another repository or base branch outside the root grant;
- changing or bypassing branch protection;
- approving one's own PR as a substitute for independent verification;
- merging an existing PR retroactively under this policy;
- using direct branch-ref updates or force pushes as a substitute for a PR merge.

This initial boundary allows AIX to prove its merge lifecycle on the integration branch before the owner considers expanding it.

## Execution protocol (future capability; disabled during bootstrap)

The following protocol describes a future AIX-controlled merge implementation. It is not permission to merge under D-011. Until the owner explicitly activates that capability, agents stop after preparing the PR handoff described above.

1. Receive a merge proposal for a specific PR and head SHA.
2. Validate task lineage, delegation scope, caller identity, and temporal authority.
3. Obtain independent verification and evidence bound to that SHA.
4. Ask the PDP for a fresh decision on the exact merge envelope.
5. The PEP re-fetches the PR and confirms the head SHA and all relevant conditions have not changed.
6. Consume the single-use authorization and perform the normal GitHub PR merge.
7. Verify GitHub reports `merged = true` and capture the resulting merge SHA.
8. Write an audit event containing the request ID, principal, task/delegation lineage, verifier, PR, base, head SHA, merge method, policy version, decision, timestamp, result, and merge SHA.
9. Return the outcome and evidence to the parent task.

If the merge call times out or its result is ambiguous, do not blindly retry. Re-fetch the PR and determine whether it already merged before taking another action.

## Failure behavior

Deny and report the reason when:

- any required field or evidence is absent;
- the PR changes after review;
- the verifier is the author or lacks authority;
- tests are missing, stale, or tied to another commit;
- reviews or branch protections are unsatisfied;
- the task or grant is expired or revoked;
- the PDP, identity service, audit service, or revocation service is unavailable;
- GitHub's returned state conflicts with the authorization assumptions.

No fallback path may bypass the policy decision or enforcement point.

## Audit and accountability

Record both successful and denied merge attempts. Audit records must be tamper-evident and preserve task lineage, temporal lineage, evidence references, and the exact commit identities involved. Never log credentials or access tokens.

## Implementation status and acceptance criteria

This document defines the required behavior. It does **not** mean the AIX runtime can currently self-merge.

Runtime implementation is complete only when:

- the merge capability is represented in the canonical AIX authorization model;
- the PDP can authorize or deny the exact merge envelope;
- the PEP cannot merge without a fresh, single-use authorization;
- the independent-verifier requirement is enforced;
- head-SHA changes invalidate prior authorization;
- expiry, replay, revocation, policy outage, and audit failure tests pass;
- the originating root-grant repository and branch scope is enforced, including the current integration-branch-only boundary;
- integration tests prove that a GitHub merge cannot be reached through an alternate path;
- a successful test merge into the integration branch is independently verified.

GitHub Actions are not part of this implementation. Test commands and evidence must be run and recorded through an approved non-Actions process.

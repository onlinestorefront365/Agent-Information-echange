# AIX-001: Security Conformance Specification

Status: **Proposed test baseline; not a certification.**

Branch: `development/aix-001-security-conformance`

Base: `integration/aix-quik-unification`

## Purpose

AIX must prove its governing security invariants through executable tests before it can be certified and deployed as an immutable authority over other repositories, libraries, or agent networks.

This work package establishes the conformance baseline. It does not claim the current reference kernel is production-ready, and it does not authorize deployment, publication, changes to protected branches, or changes to the AIX release authority.

## Certification rule

AIX is not eligible for certification merely because its unit tests pass. Certification requires:

1. Every applicable invariant below has an executable test.
2. Every test passes against the exact candidate commit.
3. Adversarial tests cover denial paths, malformed state, concurrency, replay, revocation, and attempted authority escalation.
4. Independent verification is performed by an agent other than the author of the implementation under review.
5. Test evidence is bound to the exact commit SHA and policy/schema versions.
6. All limitations that cannot be proven in the reference environment are explicitly documented.
7. The candidate release is reviewed and explicitly approved through the separate release authority.

A test pass is evidence for a bounded claim, not proof of total security.

## Security invariants and evidence map

| ID | Invariant | Existing evidence | AIX-001 evidence | Status |
|---|---|---|---|---|
| AUTH-01 | Identity is authenticated independently of agent-supplied claims. | Root-authority verifier and authenticated-agent parameters in `tests/test_core.py`. | Root authority and caller-identity denial cases. | Partial: transport identity integration remains unproven. |
| AUTH-02 | Identity, reputation, ownership, tool access, and prior success never imply authority. | Root grant and revocation authority denial tests. | Preserve negative authority tests. | Reference-kernel coverage. |
| GRANT-01 | Root grants require a trusted authority proof. | `test_untrusted_name_cannot_issue_or_revoke`. | Retain as mandatory gate. | Covered at injected-verifier boundary. |
| DELEG-01 | Delegation is explicit and default-deny. | `test_child_can_only_redelegate_if_delegate_is_passed`. | Retain as mandatory gate. | Covered. |
| DELEG-02 | Delegation may be recursive without an arbitrary architectural depth ceiling. | Existing test exercises 12 generations. | Exercise 64 generations. | Bounded evidence only; no finite test proves mathematical infinity. |
| DELEG-03 | Child actions, resources, budget, and validity cannot exceed parent authority. | Existing shared-budget and delegation checks. | Add independent negative cases for each dimension. | Expanded coverage. |
| LINEAGE-01 | Every child grant remains linked to its actual parent task and grant. | Runtime ancestry validation. | Re-sign altered ancestry in test storage and verify denial. | Expanded adversarial coverage. |
| TIME-01 | Authority is valid only inside its own and every ancestor's temporal window. | Expired grant and child-window checks. | Add explicit parent-window escalation cases. | Expanded coverage. |
| ACTION-01 | Authorization is bound to the exact action, resource, and parameters executed. | Action substitution and parameter-binding tests. | Retain as mandatory gate. | Covered at in-process executor boundary. |
| REPLAY-01 | A request nonce is single-use and survives process restart. | `test_revocation_and_nonce_survive_restart`. | Verify concurrent reuse is denied across two live kernel instances. | Expanded coverage. |
| REVOKE-01 | Revocation of an ancestor invalidates all descendants. | `test_parent_revocation_contains_all_descendants`. | Verify denial from a separately opened kernel instance. | Expanded coverage. |
| BUDGET-01 | Descendants share ancestor budget; delegation cannot multiply it. | Shared ancestor budget tests. | Retain as mandatory gate. | Covered in reference database model. |
| AUDIT-01 | Audit modification is detectable. | `test_audit_tampering_is_detected`. | Retain as mandatory gate. | Covered only relative to local key and available chain. |
| PEP-01 | Protected execution cannot be performed by substituting an agent-provided callable. | Host-registered executor tests. | Retain as mandatory gate. | In-process boundary only. |

## Required test commands

The project currently uses the standard-library unittest runner:

```bash
python -m unittest discover -s tests -v
```

No GitHub Actions or other CI workflow may be added under accepted decision D-004. Tests must be run in an explicitly approved local or manual environment, and the exact command, environment, commit SHA, and result must be recorded.

## Known limits that block production certification

The current integration implementation is a reference kernel. Passing its tests does not establish these production properties:

- **Transport identity:** The trusted caller identity must be injected by a separately secured authentication layer. The reference tests do not prove a real mTLS, workload identity, or equivalent integration.
- **Key custody:** HMAC is a reference signer. Production requires a separately controlled signing service, key identifiers, rotation, compromise recovery, and an asymmetric trust model appropriate to deployment.
- **Distributed consistency:** SQLite transactions provide local durable state. Multi-process and multi-host deployment requires a defined consistency and availability model for grants, revocation, nonce consumption, budgets, and audit ordering.
- **Trusted time:** A production trusted clock, skew policy, monotonic ordering, and behavior during clock rollback must be specified and tested.
- **Audit anchoring:** A local hash chain is not independently immutable. Production checkpoints must be anchored outside the authority of the execution agents and the system being audited.
- **Complete mediation:** Every tool, API, filesystem, repository, library, network, and data operation must be forced through an enforcement point. The reference kernel cannot prove that external paths have no bypass.
- **Repository protection:** The AIX source repository, certified runtime artifact, policy configuration, trust roots, and release channel need distinct write boundaries. Agents working under AIX must not be able to alter the authority that governs them.
- **Release immutability:** A certified release must be pinned to an exact source commit and verifiable artifact. Upgrades must be separately built, verified, and approved; the currently deployed AIX instance cannot authorize its own replacement.
- **Temporal and parallel orchestration:** Task dependencies, temporal validity/order, and safe parallel execution are distinct linked models. Kernel unit tests alone do not prove conflict-free orchestration.

These are not optional documentation notes. Each requires a concrete design and evidence before the corresponding production claim can be made.

## AIX-002 hardening and known findings

Branch: `development/aix-002-conformance-hardening`, based on `development/aix-001-security-conformance`.

AIX-002 is a separate scoped work item, as required by the AIX-001 boundary below. It contains exactly one kernel change, isolated in its own commit, plus test hardening:

- `verify_audit_chain` previously raised `KeyError` on a tampered event that lacked a `sequence` key, which made `tests/test_core.py::test_audit_tampering_is_detected` fail on integration head `8b0541d`. It now returns `False` for unparsable, non-object, or structurally incomplete events.
- Existing AIX-001 assertions now check the denial reason, so an unrelated denial can no longer satisfy a test. The non-delegable test requests only actions the parent holds, so it fails if the `delegate` check is removed (verified by mutation).
- New tests cover authorization and mid-chain revocation at depth 64, and a database writer without the signing key modifying or inserting grants.

### Known findings (recorded as `expectedFailure` tests)

Each test states the desired behavior and fails today. An unexpected success means a fix landed and the decorator must be removed deliberately.

| ID | Invariant | Finding | Needed to close |
|---|---|---|---|
| FINDING-01 | LINEAGE-01 | Task IDs may repeat within a lineage (`T0 -> T1 -> T0`) through the public `delegate()` API. | Reject a child task ID that already appears in the ancestor chain; decide on global task-ID uniqueness. |
| FINDING-02 | REVOKE-01 | The `revoked` table is unauthenticated. A database-only writer can delete rows and revive a revoked grant while the audit chain still verifies. | Authenticate or hash-chain revocation state, or place it in an enforcement-owned store. |
| FINDING-03 | REPLAY-01 | The `nonces` table is unauthenticated; deleting rows re-enables replay. | Same as FINDING-02. |
| FINDING-04 | BUDGET-01 | The `budgets` counters are unauthenticated and can be reset. | Same as FINDING-02. |
| FINDING-05 | AUDIT-01 | Deleting the newest audit rows leaves a chain that still verifies. | An externally anchored audit head or checkpoint. |

### AIX-003: enforcement layer evidence map (branch `development/aix-003-quik-enforcement`)

| ID | Invariant | Evidence |
|---|---|---|
| ENF-01 | Ambient roles never grant or override authority. | `test_action_outside_grant_is_denied_and_context_has_no_roles`, `test_revoked_grant_stops_before_any_enforcement_stage` |
| ENF-02 | An empty, shortened, no-op, or reordered pipeline denies. | `test_empty_removed_noop_or_reordered_stages_deny_without_executing`, `test_registration_and_construction_are_fail_closed` |
| ENF-03 | The tool runs only after authorization, schema, ownership, and risk stages. | `test_authorized_call_executes_with_grant_derived_context_and_audit`, `test_schema_rejects_injected_fields_before_ownership`, `test_tenant_isolation_denies_other_tenants_resources` |
| ENF-04 | Approval is bound to exact arguments, single use, and expires on the kernel clock. | `test_high_risk_needs_independent_approval_and_is_single_use`, `test_tampered_arguments_do_not_ride_on_an_existing_approval`, `test_approval_expires_with_the_kernel_clock` |
| ENF-05 | Approval is an AIX-authorized operation with lineage-disjoint reviewer independence. | `test_reviewer_must_be_authorized_independent_and_bound_to_the_verdict` |
| ENF-06 | Competing decisions resolve atomically, exactly once. | `test_competing_decisions_are_atomic` |
| ENF-07 | Execution requires a committed audit event; audit failure blocks the tool. | `test_audit_outage_before_execution_blocks_the_tool` |

Limits: the approval store is in-memory and single-process; reviewer identity must come from an authenticated transport; the stage-completion check is an in-process control, not a sandbox; handlers still run under whatever isolation the host provides.

### Observations that are not yet tests

- **Merge evaluator not integrated.** `aix_governance/merge_authorization.py` is separate from the kernel and still permits: a merge into a repo and branch pair the grant never paired (repository and branch sets are independent); the verifier being the executor; one grant covering many PRs; and caller-supplied `now`, `revoked`, and root grant. It must be rebuilt on kernel grants or retired before merge authority is claimed.
- **Scaling with unbounded depth and fan-out.** `authorize` updates a budget row for every ancestor inside one global write transaction, and `revoke` rescans the whole grants table for each descendant. Cost grows with depth and total grant count. A parent-to-child index and a measured performance bound are needed.
- **Sibling budget starvation.** Descendants share ancestor budget, so one child can exhaust a parent's budget. This is a design decision to record; no reservation mechanism exists.
- **Verifier independence.** Independence is defined as a different identity string. Under recursive delegation, author, verifier, and executor can share one delegation lineage. A lineage-based definition is required in the specification.

## Scope boundaries for AIX-001

This work package may add conformance documentation and tests on its own development branch.

It must not:
- modify `main` or `integration/aix-quik-unification`;
- change the enforcement kernel merely to make a test pass;
- add GitHub Actions or another unapproved CI workflow;
- change repository protections, secrets, credentials, deployment, publication, or release settings;
- declare AIX certified or production-ready;
- grant agents authority to change their own governing policy or release authority.

If a test exposes a defect, record it as a finding with the exact failing test and affected invariant. Fixes must be separate, scoped work items with their own reviewable diffs.

## Exit criteria

AIX-001 is complete when:
- the new adversarial tests are committed;
- the full existing and new test suite has been run in an approved environment;
- each pass or failure is recorded against the exact commit;
- every uncovered production limitation remains visible;
- an independent verifier reviews the test quality and confirms that the tests exercise the stated invariants.

Completion of AIX-001 does **not** certify AIX. It establishes the first measurable gate toward certification.

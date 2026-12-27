# AIX Zero-Trust Core: Reference Kernel

This branch contains the first executable AIX enforcement kernel aligned with the binding decisions in `decisions.md`. It is a reference implementation, not a production-ready distributed security service.

## Implemented controls

- Root-grant issuance and revocation require an authority identity on an explicit trusted-authority allowlist plus a credential accepted by a configured cryptographic authority-verifier callback. The identity and credential must be injected by trusted authentication middleware; never accept either from an agent message.
- Grants are HMAC-SHA256 signed. The signing key and the separate audit key must be supplied from protected secret storage, never source control.
- Child grants may recursively delegate only when `delegate` is explicitly present in the parent's actions and is explicitly included in the child's actions. There is no fixed depth or fan-out cap.
- Every child grant narrows or preserves its parent's actions, resources, budget ceiling, principal, task lineage, and temporal window.
- An iterative ancestry walk checks every ancestor's signature, policy version, validity, and revocation state. Revoking a grant walks and revokes all descendants.
- Trusted time is obtained from the kernel's injected clock. Requests cannot choose the time used to validate grants. The clock dependency is for controlled testing and must be bound to a trusted system clock in deployment.
- Requests are fresh, nonce-protected, and bound to a parameter digest.
- Execution dispatches only to host-registered handlers keyed by the exact action and resource. Callers cannot pass an arbitrary callable to `execute`.
- Each successful protected operation consumes one budget unit from the grant and every ancestor in its chain. This makes descendant spending draw from the same shared ancestor budget rather than multiplying it across children.
- SQLite persists grants, revocations, nonce consumption, budget consumption, and audit events across process restarts.
- Audit events are HMAC-authenticated and hash-linked. Denials, delegation failures, revocation failures, and execution failures are recorded.

## Minimal usage

```python
from datetime import datetime, timedelta, timezone
from aix import AIX, HMACSigner, AuthorizationRequest, parameters_digest

aix = AIX(
    HMACSigner(load_secret("AIX_GRANT_SIGNING_KEY")),
    database="/var/lib/aix/state.sqlite3",
    audit_key=load_secret("AIX_AUDIT_KEY"),
    trusted_authorities={"human-root"},
    authority_verifier=verify_owner_credential,
)

aix.register_executor(
    action="records.read",
    resource="records:project-a",
    handler=lambda parameters: read_records(parameters),
)

now = datetime.now(timezone.utc)
grant = aix.issue_root_grant(
    authenticated_authority_id=trusted_identity_from_middleware(),
    authority_credential=owner_credential_from_middleware(),
    agent_id="planner-1",
    principal_id="human-1",
    task_id="task-001",
    actions={"records.read", "delegate"},
    resources={"records:project-a"},
    budget_limit=100,
    not_before=now,
    expires_at=now + timedelta(minutes=10),
)

parameters = {"record_id": "r-17"}
request = AuthorizationRequest(
    request_id="req-001",
    nonce="unique-single-use-nonce",
    agent_id="planner-1",
    grant_id=grant.grant_id,
    task_id="task-001",
    action="records.read",
    resource="records:project-a",
    parameters_hash=parameters_digest(parameters),
    requested_at=now,
    policy_version="aix-policy-v1",
)
result = aix.execute(
    request,
    authenticated_agent_id=trusted_agent_identity_from_middleware(),
    parameters=parameters,
)
```

The functions `load_secret`, `verify_owner_credential`, `owner_credential_from_middleware`, `trusted_identity_from_middleware`, `trusted_agent_identity_from_middleware`, and `read_records` above are deployment-owned examples, not functions supplied by this package.

## Security boundary and remaining production work

- The caller identity parameters are trusted only when populated by authenticated middleware, such as verified workload identity. The reference package does not implement mTLS, an identity provider, or credential issuance.
- The trusted-authority allowlist is meaningful only when the authority identity is cryptographically authenticated before it reaches this kernel. A caller-controlled string is not proof of identity.
- SQLite is durable across restarts and serializes writers, but this reference is not a complete multi-host transactional PEP. Production must use a shared transactional datastore and hold the authorization/revocation consistency boundary through protected execution.
- The HMAC audit chain detects database-only edits when the audit key remains secret. A database administrator able to truncate the entire log can still remove history. Production must anchor signed sequence/hash checkpoints in an independently administered append-only system and verify the external checkpoint on recovery.
- The reference budget unit is one successful authorized operation. Production must define cost units, provider billing reconciliation, reservations, refunds, and atomic cross-service accounting for monetary spend.
- The host must register only trusted executor implementations. Every tool, API, filesystem, message, and network path must be mediated; a direct bypass invalidates the security model.
- The in-process lock protects concurrent calls through one AIX instance. Distributed deployments need leases or transactions that prevent revocation from racing with execution across processes.
- Key rotation, asymmetric signatures, KMS/HSM integration, backup/restore, disaster recovery, policy migration, and operational monitoring remain deployment requirements.

## Manual verification

GitHub Actions and workflow automation are prohibited by decision D-004. Run checks manually in a clean Python 3.10+ environment:

```bash
python -m unittest discover -s tests -v
```

Record the interpreter version, command, exit status, and commit SHA with the review evidence. Do not claim a check passed unless it was actually run.

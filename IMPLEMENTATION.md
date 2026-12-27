# AIX Zero-Trust Core (Reference Implementation)

This repository now includes an executable Python reference kernel for the AIX enforcement model.

## What is implemented

- Administrative root-grant issuance.
- HMAC-signed, immutable authorization grants.
- Child delegation constrained to a subset of parent actions and resources.
- Task ancestry and parent-grant validation.
- Time-bounded grants with parent-bounded expiry.
- Per-request identity binding, freshness checks, and nonce replay rejection.
- Default-deny authorization through a mediated `execute` entry point.
- Parent-to-descendant revocation.
- Tamper-evident, hash-chained in-memory audit events.
- Automated tests for the main allow/deny paths.

## Quick start

Requires Python 3.10+.

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

Minimal use:

```python
from datetime import datetime, timedelta, timezone
from aix import AIX, HMACGrantSigner, AuthorizationRequest

now = datetime.now(timezone.utc)
aix = AIX(HMACGrantSigner(b"replace-with-at-least-32-random-secret-bytes"))

grant = aix.issue_root_grant(
    authority_id="trusted-admin",
    agent_id="planner-1",
    principal_id="principal-1",
    task_id="task-001",
    actions={"read", "delegate"},
    resources={"records:project-a"},
    not_before=now,
    expires_at=now + timedelta(minutes=5),
)

request = AuthorizationRequest(
    request_id="req-001",
    nonce="unique-single-use-nonce",
    agent_id="planner-1",
    grant_id=grant.grant_id,
    task_id="task-001",
    action="read",
    resource="records:project-a",
    requested_at=now,
    policy_version="aix-policy-v1",
)

result = aix.execute(
    request,
    authenticated_agent_id="planner-1",  # injected by trusted transport auth
    operation=lambda: "protected operation ran",
)
print(result)
```

## Security boundary and limitations

This is a reference kernel, not a production-ready distributed authorization service.

- `authenticated_agent_id` must come from a trusted transport authenticator (for example, verified mTLS workload identity), never from an agent-controlled message field.
- HMAC is a dependency-free demonstration signer. Production should use asymmetric signatures, key identifiers, rotation, revocation, and KMS/HSM-backed private keys.
- `MemoryState` is process-local and non-durable. Production requires transactional shared storage for grants, nonce consumption, revocation, and audit sequencing. Nonce consumption and authorization must be atomic across replicas.
- The audit hash chain detects modification only relative to a trusted checkpoint. Production must periodically anchor signed checkpoints in independently controlled immutable storage.
- The sample clock check assumes synchronized trusted clocks. Production must define clock-skew bounds and trusted time sources.
- Resource and action matching are exact-string only. A production policy language must define canonical resource identifiers and safe hierarchical matching.
- The reference `execute` method demonstrates the PEP boundary. Production must ensure every tool, API, data, and network path is technically forced through an equivalent enforcement point.

**Never deploy this in-memory demo as the sole production security control.**

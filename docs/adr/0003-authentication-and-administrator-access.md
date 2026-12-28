# ADR 0003: Authentication and administrator access

Status: Accepted  
Date: 2026-07-15

## Context

Most prediction pages may be publicly readable, but provider configuration, manual
overrides, model promotion, prediction publication, ingestion runs, and audit data
are privileged. Provider credentials must never reach browser code. The foundation
must run locally without requiring a commercial identity account while retaining a
path to federated production login.

Stateless browser JWTs are difficult to revoke and are often exposed to script
access when implemented carelessly. Building a complete consumer identity product
is outside the MVP.

## Decision

FastAPI owns authentication and authorization. Browser authentication uses an
opaque, high-entropy session identifier in an HttpOnly cookie. Session records are
durable in PostgreSQL; Redis may cache them but is not authoritative.

Phase 1 supports a local administrator created by an explicit server-side bootstrap
command:

- password hashes use Argon2id with versioned parameters;
- plaintext credentials are never logged, seeded in source control, or returned
  after creation;
- bootstrap is idempotent by normalized username/email and refuses weak defaults;
- login rotates the session identifier;
- logout and role changes revoke sessions;
- session expiry has both idle and absolute limits.

An identity-provider interface permits OIDC in production. Linking an OIDC identity
does not change role checks or audit semantics.

## Cookie, CSRF, and network policy

- Use Secure, HttpOnly, SameSite=Lax cookies in production.
- Permit non-Secure cookies only in an explicit local-development configuration.
- Prefer a same-origin /api proxy from Next.js to FastAPI.
- Protect cookie-authenticated state changes with a session-bound CSRF token
  required in a custom header.
- Enforce a narrow origin allowlist and reject wildcard credentialed CORS.
- Apply login, simulation, ingestion, and admin rate limits separately.
- Rotate session identifiers after authentication and privilege changes.
- Do not store provider keys, access tokens, or session identifiers in localStorage.

## Authorization

Initial roles are:

- viewer: authenticated access where deployment policy requires it;
- analyst: creates private scenarios and backtests;
- operator: runs ingestion and resolves provider issues;
- model_admin: registers and promotes model versions;
- administrator: manages users, roles, providers, and global settings.

Public read endpoints may allow anonymous access by deployment policy. Expensive
simulation commands can require authentication or tighter anonymous quotas.
Every administration endpoint enforces a named permission server-side.

Manual overrides, provider changes, model promotion, publication, blind-result
reveal, and role changes create audit records with actor, request ID, timestamp,
target, and safe change summary.

## Secret handling

Provider, object-storage, database, OIDC, monitoring, and optional LLM credentials
are loaded and validated server-side. Next.js environment variables exposed to the
browser are allowlisted and must never contain credentials. Logs and error events
redact known secret fields.

## Consequences

Benefits:

- revocable sessions and centralized authorization;
- no external identity account needed for local foundation work;
- OIDC can be introduced without rewriting domain permissions;
- browser code never needs provider credentials.

Costs:

- the backend must operate session cleanup, password policy, and CSRF protection;
- production deployments must configure same-origin proxying or exact cookie/CORS
  behavior;
- account recovery and broader consumer identity are intentionally deferred.

## Alternatives rejected

Long-lived JWTs stored in browser storage were rejected because revocation and token
exposure risks outweigh their benefit here.

Frontend-only role checks were rejected because they do not secure API commands.

Mandatory vendor-specific authentication was rejected because the foundation must
remain portable and runnable locally.

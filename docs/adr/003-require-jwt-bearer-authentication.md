# ADR 003: Require JWT bearer authentication by default

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | Issue 2 in the template repository |

## Problem Statement

Services generated from the template sit behind a platform gateway, but a forgotten check on a new
route must not expose data. Services also need the caller's identity for logs and decisions, and the
identity provider's keys rotate.

## Decision

- A pure ASGI middleware rejects every request whose path is not on the exact operational allow-list
  unless it carries a valid bearer JWT. Protection is therefore opt-out, not opt-in.
- Tokens are verified with PyJWT against keys from `OIDC_JWKS_URL` or the issuer's discovery
  document: allowed asymmetric algorithms only, exact `iss`, required `aud` member, required `exp`
  and `iat` with leeway.
- Our own async `JwksCache` uses the shared, traced HTTP client; refreshes on unknown key ids are
  limited to one per 30 seconds, and an unreachable key set with nothing cached answers 503.
- The verified claims are available to handlers through `CurrentPrincipal`, and `sub` is logged as
  `user.id`.
- The OpenAPI document declares a `bearerAuth` scheme, `security: []` on the allow-list and a 401
  response on every protected operation; a test checks it against behaviour.

## Reasons

| Option | Why not chosen |
|---|---|
| `PyJWKClient` | Synchronous urllib calls on the event loop, not stubbable with respx and not traced. |
| `Depends(HTTPBearer)` per router | Protection becomes opt-in, so a forgotten dependency is a hole. |
| Leave authentication to the gateway | The service could not trust identity headers, and local or direct calls would be unprotected. |
| joserfc | Capable, but PyJWT is the more common choice and covers every need here. |

## Consequences

**Positive:** new routes are protected by default; key rotation and identity provider outages are
handled; Swagger UI can authorise with a pasted token.

**Negative:** every service needs an issuer and audience to start, or must set `AUTH_ENABLED=false`
explicitly, which `/health` reports as `WARN`.

**Neutral:** authorisation (who may do what) stays with each service's handlers.

## Work needed

- Point `OIDC_ISSUER` and `OIDC_AUDIENCE` at the platform's identity provider when deploying.

## Related documents

- [Authentication](../AUTHENTICATION.md), [ADR 000](000-service-baseline.md)

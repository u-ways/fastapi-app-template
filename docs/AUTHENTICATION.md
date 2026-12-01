# Authentication

- [What is protected](#what-is-protected)
- [Settings](#settings)
- [Where the keys come from](#where-the-keys-come-from)
- [Local tokens](#local-tokens)
- [Swagger UI](#swagger-ui)
- [Adding a route](#adding-a-route)
- [Responses](#responses)

## What is protected

Every path needs a valid `Authorization: Bearer <JWT>` header, except these exact paths:
`/health`, `/health/liveness`, `/metrics`, `/docs`, `/docs/oauth2-redirect`, `/redoc` and
`/openapi.json`. The comparison is exact, so `/healthz` or `/health/../greetings/alice` still need a
token. The list lives in `src/app/paths.py`. WebSocket routes need the same header on the handshake.

## Settings

| Variable | Meaning |
|---|---|
| `AUTH_ENABLED` | `true` by default. `false` serves every route anonymously, logs a warning and reports `WARN` in `/health`. |
| `OIDC_ISSUER` | the exact `iss` value tokens must carry; required with authentication |
| `OIDC_AUDIENCE` | a value that must be in the token's `aud`; required with authentication |
| `OIDC_JWKS_URL` | where the signing keys are; discovered from the issuer when unset |
| `AUTH_ALGORITHMS` | accepted algorithms, `RS256,ES256` by default; `none` and HMAC are refused at startup |
| `AUTH_LEEWAY_SECONDS` | clock skew for `exp` and `iat`, 30 by default; both claims are required |
| `AUTH_JWKS_CACHE_SECONDS` | key cache lifetime, 300 by default |

## Where the keys come from

1. With `OIDC_JWKS_URL` set, keys are fetched from it. Otherwise the service reads `jwks_uri` from
   `<OIDC_ISSUER>/.well-known/openid-configuration` once.
2. Keys are cached for `AUTH_JWKS_CACHE_SECONDS`. A token whose `kid` is not cached triggers one
   refresh, at most once every 30 seconds, so key rotation works and a flood of made-up key ids
   cannot hammer the identity provider.
3. If the keys cannot be fetched and none are cached, requests get `503` rather than `401`: an
   identity provider outage is not a credentials problem. Cached keys keep working during an outage.
4. After a failed fetch the next attempt waits 5 seconds, so an outage costs at most one fetch (and
   one warning) per 5 seconds. While a fetch is in flight, requests whose key is cached do not wait
   for it.

Fetches use the shared HTTP client, so they are traced and time out after 5 seconds.

## Local tokens

The local stack runs [mock-oauth2-server](https://github.com/navikt/mock-oauth2-server) as a stub
identity provider on `127.0.0.1:8085`:

```sh
just build-image deploy-app                                                        # start app, stub IdP and dashboard
curl -H "Authorization: Bearer $(just mint-token)" http://127.0.0.1:8080/greetings/ada  # call a protected route
```

`just mint-token` requests a client-credentials token (`client_id=local-dev`, `scope=fastapi-app-template`)
and prints only the access token. The stub puts the scope into `aud` and the client id into `sub`.

> [!WARNING]
> The stub writes the URL it was called on into `iss`. Mint tokens through the same host and port
> the app is configured with (`OIDC_ISSUER=http://127.0.0.1:${OIDC_PORT:-8085}/default`), or the
> app rejects them with `401`. Over `ssh -L`, use identical local and remote port numbers.

## Swagger UI

Open `http://127.0.0.1:8080/docs`, choose **Authorize**, paste the output of `just mint-token` and
confirm. Every request from the page then carries the token. The token is not stored in the
browser, so a reload asks for it again.

## Adding a route

New routes are protected without extra code. To read the caller's identity, add the
`CurrentPrincipal` dependency:

```python
from app.auth import CurrentPrincipal

@router.get("/orders")
async def list_orders(principal: CurrentPrincipal) -> list[Order]:
    owner = principal["sub"] if principal else None
    ...
```

`principal` holds the verified claims, or `None` when authentication is disabled, in HTTP and
WebSocket handlers alike. To make a route anonymous, add its exact path to `OPERATIONAL_PATHS`; it is
then also excluded from tracing, metrics and wide events, so do this only for operational endpoints.

## Responses

| Situation | Status | `WWW-Authenticate` |
|---|---|---|
| No token | 401 | `Bearer` |
| Expired, wrong issuer or audience, bad signature, disallowed algorithm, unknown key | 401 | `Bearer error="invalid_token"` |
| Keys unreachable and none cached | 503 | none (`Retry-After: 5`) |

A refused WebSocket handshake is closed before it is accepted: with code `1008` (policy violation)
for a missing or invalid token, and `1013` (try again later) when the keys are unreachable. Clients
see the handshake fail with HTTP 403.

___

[Back to the README](../README.md) · [ADR 003](adr/003-require-jwt-bearer-authentication.md)

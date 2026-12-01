# ADR 008: Carry only the OpenChoreo workload descriptor

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | OpenSpec change `add-platform-integration` of the template |

## Problem Statement

The oss-platform internal developer platform runs services on OpenChoreo, which deploys a prebuilt
image from a Component and a Workload. The platform's `osp` CLI registers each new service. The
repository has to tell the platform how the service listens and which settings are fixed, without
taking over decisions the platform owns (placement, component type, ownership in the portal) and
without breaking deployments to plain Kubernetes.

## Decision

- The repository carries one OpenChoreo file, `workload.yaml`, the upstream workload descriptor at
  the repository root: one HTTP endpoint `http` on 8080 with `external` visibility and the committed
  OpenAPI document as its schema, plus the environment-independent settings `FAULT_EVERY="0"`,
  `METRICS_ENABLED="true"` and `OIDC_AUDIENCE` (the app name).
- The platform creates the Component and the Workload through its API and adds the image, the
  placement and the per-environment identity settings `OIDC_ISSUER` and `OIDC_JWKS_URL`.
- The descriptor is validated twice: `just check` validates it against a JSON Schema transcribed
  from the `occ` v1.3.3 descriptor structs with unknown keys rejected, plus the contract rules (one
  endpoint, each variable once, no URL or `host:port` literal, secrets only through `secretKeyRef`,
  fixed switches, audience equal to the name, schema file present); `just render-workload` and
  `just check-manifests` convert it with the pinned `occ` container, offline.
- Platform-owned objects never live in the repository.

## Reasons

| Option | Why not chosen |
|---|---|
| A Component manifest in the repository | It would be a second ownership record that ownership transfers never update, and it would hard-code a platform component type into every service. |
| OpenChoreo's build plane building from source | CI already builds, scans and publishes once; the server would need GitHub credentials, and building twice breaks "built once, promoted". |
| Only the real converter, no schema | `occ` ignores unknown keys, so a typo such as `endpoint:` would vanish silently. |
| Only the schema, no converter | The schema is a transcription; only the pinned `occ` proves the platform reads the file the same way. |

## Consequences

**Positive:** one small, platform-neutral file per service; the platform supplies two variables;
mistakes fail `just check` before a release exists.

**Negative:** the transcribed schema must be re-checked when the platform moves to a newer OpenChoreo
release, together with the `occ` pin. The single `external` endpoint also serves `/metrics` without
authentication, so the platform's external route must not forward `/metrics`
([Platform integration](../PLATFORM.md#openchoreo)).

**Neutral:** the descriptor is ignored on plain Kubernetes, where `deploy/kubernetes/` applies
instead (ADR 009).

## Work needed

- Bump the `occ` pin and the schema together with the platform's OpenChoreo release; a pin test fails
  when the schema names another `occ` release.
- Serve metrics on a separate container port that no route exposes, and point the PodMonitor at it.

## Related documents

- [Platform integration](../PLATFORM.md), [ADR 009](009-kustomize-base-with-canary-component.md),
  [ADR 003](003-require-jwt-bearer-authentication.md)

# Platform integration

- [At a glance](#at-a-glance)
- [OpenChoreo](#openchoreo)
- [Identity settings](#identity-settings)
- [Ownership](#ownership)
- [Plain Kubernetes](#plain-kubernetes)
- [Release evidence](#release-evidence)
- [Canary drills](#canary-drills)
- [Upgrading tool pins](#upgrading-tool-pins)

This guide is the contract between this service and the platform that runs it: what the repository
publishes, and what a platform must supply. It is written for the oss-platform internal developer
platform (OpenChoreo with Argo Rollouts, Gatekeeper and Prometheus), and the same files deploy to any
Kubernetes cluster without it.

## At a glance

| Item | Value |
|---|---|
| Port | 8080, container port `http` |
| Probes | liveness and start-up `GET /health/liveness`, readiness `GET /health` |

## OpenChoreo

The repository carries exactly one OpenChoreo file: [`workload.yaml`](../workload.yaml), OpenChoreo's
workload descriptor in its upstream format at the repository root. It holds only values that are the
same in every environment:

- one HTTP endpoint named `http` on port 8080 with `external` visibility, whose schema is the
  committed [OpenAPI document](api/openapi.json), so the portal shows the API;
- `FAULT_EVERY="0"`, the drill switch (see [Canary drills](#canary-drills));
- `METRICS_ENABLED="true"`, a prerequisite of canary analysis that must stay `true`;
- `OIDC_AUDIENCE`, set to the app name (see [Identity settings](#identity-settings)).

The platform owns everything else. Its `osp` CLI creates the repository from this template, then the
OpenChoreo Component and Workload through the OpenChoreo API: it converts `workload.yaml` (each env
`name` becomes `key`), sets the image to `ghcr.io/<owner>/<repo>:<full commit SHA>` from this
repository's `CI.yml` `Publish` job, and adds the identity settings below. The repository therefore
holds no Component, namespace, project or component type, and no OpenChoreo build: CI builds, scans
and publishes the image once, and OpenChoreo deploys and promotes it.

The contract assumes the platform's golden-path component type `deployment/rollout-service`. That type
takes the container, probe and scrape port from the single HTTP endpoint (so `port` and `targetPort`
must agree, which is why the endpoint sets no `targetPort`), stamps the `commit-sha` annotation from an
image tag of exactly 40 lower-case hex characters, and renders an Argo Rollout in production. A
Component of another type gets no `commit-sha`, and the platform's coverage policy denies it in
staging and production.

`just render-workload [image=<ref>]` converts the descriptor with the same `occ` release the platform
pins, in a container without network access, and prints the Workload (default image: the `HEAD`
image). `just check` validates the descriptor against the upstream format, rejecting unknown keys,
which `occ` itself would silently ignore. It also rejects a second endpoint, a URL or `host:port`
literal, a `*_TOKEN`, `*_PASSWORD` or `*_SECRET` variable without `secretKeyRef`, changed delivery
switches and an audience other than the app name.

To change a setting for one environment, override it in that environment's release binding
(`ReleaseBinding.spec.workloadOverrides.container.env`), never in `workload.yaml`: for example
`FAULT_EVERY=2` in production for a drill, removed afterwards.

## Identity settings

The service refuses to start without `OIDC_ISSUER` and `OIDC_AUDIENCE` while `AUTH_ENABLED=true`
(the default; see [Authentication](AUTHENTICATION.md)). `workload.yaml` already sets `OIDC_AUDIENCE`
to the app name, the same in every environment.

The platform supplies exactly these settings per environment:

- `OIDC_ISSUER`: the issuer URL, equal to the `iss` claim of the tokens the service must accept.
- `OIDC_JWKS_URL`: the key set URL, at an address reachable from inside the pod.

Set `OIDC_JWKS_URL` even when the issuer publishes a discovery document: the service fetches keys from
it and skips discovery only when it is set. A `*.localhost` issuer host may resolve to the pod's own
loopback, so prove the JWKS URL from inside a pod before relying on it. Today `osp` appends both
settings when it creates the Workload (from `OSP_APP_OIDC_ISSUER` and `OSP_APP_OIDC_JWKS_URL`); it only
appends what `workload.yaml` does not set, and it never needs to change `OIDC_AUDIENCE`.

## Ownership

Two files record who owns the service, in the formats the platform's `osp` writes:

| File | Holds | Template default |
|---|---|---|
| [`catalog-info.yaml`](../catalog-info.yaml) | a Backstage `Component` entity named after the app, with `spec.owner: group:default/<team>` and the annotation `github.com/project-slug: <owner>/<repo>` | `group:default/platform` |
| [`.github/CODEOWNERS`](../.github/CODEOWNERS) | comments, then the default rule `*` with the team's code owners as its first rule; path rules may follow | the repository owner |

A team name is 2 to 24 characters of lowercase letters, digits and single hyphens, starting with a
letter and ending with a letter or digit (the platform's team rule); a team has 1 to 10 code owners,
each a GitHub login or `org/team`. `just check` enforces both formats. `catalog-info.yaml` has no
`metadata.description`, because the bootstrap cannot write free text into YAML safely; the portal
shows the description `osp` sets on the Component.

`osp app create` and `osp app owner set` set `spec.owner` and `github.com/project-slug`, and give the
`*` rule the team's code owners. Without `osp`, make the same edit with:

```sh
just set-owner team=payments owners="alice bob"   # spec.owner and the * rule; nothing else changes
```

It validates the team and the owners first and writes neither file when either is invalid. It
de-duplicates owners case-insensitively (first spelling kept), inserts a missing `*` rule after the
leading comments, refuses a `*` rule that is not the first rule (moving it would change which owners
apply), and keeps comments, other keys and other rules byte for byte. Running it twice changes nothing.

Which record is authoritative: the OpenChoreo portal shows the owner from the annotation `osp` sets on
the OpenChoreo Component. `catalog-info.yaml` serves `osp` (validation, its bootstrap wait and ownership
edits) and stand-alone Backstage instances. Do not register it as a location in the OpenChoreo portal:
that would create a second `component:default/<app>` entity.

## Plain Kubernetes

## Release evidence

## Canary drills

## Upgrading tool pins

___

[Back to the README](../README.md) · [Observability](OBSERVABILITY.md)

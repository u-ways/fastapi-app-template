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
| Port | 8080, container port `http`; the only HTTP endpoint, `http`, in `workload.yaml` |
| Probes | liveness and start-up `GET /health/liveness`, readiness `GET /health` (timeout 3 s or more) |
| Shutdown | graceful within `SHUTDOWN_GRACE_SECONDS` (15 s), so the pod grace period must be longer |
| Settings in `workload.yaml` | `FAULT_EVERY="0"`, `METRICS_ENABLED="true"`, `OIDC_AUDIENCE=<app>` |
| Settings the platform supplies | `OIDC_ISSUER` and `OIDC_JWKS_URL`, per environment |
| Settings the platform may override | `FAULT_EVERY`, per environment or release, for drills |
| Metrics | `GET /metrics` on `http`, anonymous: `http_requests_total{method,route,status}`, `http_request_duration_seconds{method,route}`, `app_build_info{version,revision}` ([Observability](OBSERVABILITY.md#metrics)); the external route must not forward it ([OpenChoreo](#openchoreo)) |
| Release identity | the full commit SHA: image tag, `commit-sha` annotation, `/health` `metadata.buildSha` |
| Coverage | commit status `coverage` and `coverage-record.json` in the `test-reports` artefact |
| Ownership | `catalog-info.yaml` `spec.owner` and the `*` rule of `.github/CODEOWNERS`; the portal shows the owner `osp` sets on the Component |

| Recipe | Does |
|---|---|
| `just render-workload [image=<ref>]` | prints the OpenChoreo Workload that `workload.yaml` converts to |
| `just render-manifests sha=<sha> [components=…] [repository=…]` | prints the Kubernetes manifests for a release |
| `just check-manifests` | renders every combination and validates it (CI runs it in `Validate`) |
| `just set-owner team=<team> owners="<logins>"` | sets the owning team and the default code owners |
| `just report-coverage [sha=<sha>]` | writes the coverage record for a commit |
| `just publish-coverage` | publishes the record as the commit status `coverage` (CI only) |

## OpenChoreo

The repository carries exactly one OpenChoreo file: [`workload.yaml`](../workload.yaml), OpenChoreo's
workload descriptor in its upstream format at the repository root. It holds only values that are the
same in every environment:

- one HTTP endpoint named `http` on port 8080 with `external` visibility, whose schema is the
  committed [OpenAPI document](api/openapi.json), so the portal shows the API;
- `FAULT_EVERY="0"`, the drill switch (see [Canary drills](#canary-drills));
- `METRICS_ENABLED="true"`, a prerequisite of canary analysis that must stay `true`;
- `OIDC_AUDIENCE`, set to the app name (see [Identity settings](#identity-settings)).

> [!WARNING]
> The `http` endpoint is the only port, so it also serves `GET /metrics` without authentication
> (next to `/docs` and `/openapi.json`, which are public on purpose). With `external` visibility,
> the platform's external route must not forward `/metrics` (a path deny or an allow-list on the
> gateway); otherwise anyone can read the build version, per-route request and error rates and the
> canary's state. Prometheus scrapes the pods directly and needs no route. Serving metrics on a
> separate container port that no route exposes is a planned follow-up.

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
which `occ` itself would silently ignore. It also rejects a second endpoint, a variable declared
twice (`occ` keeps both entries and Kubernetes applies the last), a URL or `host:port` literal, a
`*_TOKEN`, `*_PASSWORD` or `*_SECRET` variable without `valueFrom.secretKeyRef` or with a literal
`value`, changed delivery switches and an audience other than the app name.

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

[`deploy/kubernetes/`](../deploy/kubernetes) deploys the service to any cluster, OpenChoreo or not:

| Path | Adds | Needs |
|---|---|---|
| `base/` | a ServiceAccount, a Deployment (2 replicas) and a ClusterIP Service on port 80, no namespace | nothing |
| `components/monitoring/` | a PodMonitor scraping `/metrics` on port `http` every 15 s | the Prometheus Operator |
| `components/canary/` | a Rollout (`workloadRef` to the Deployment, now at 0 replicas) and the AnalysisTemplate `success-rate` | Argo Rollouts, and `monitoring` |

Every pod template meets the platform's admission rules: user and group 65534, `runAsNonRoot`,
`RuntimeDefault` seccomp, no service account token, no privilege escalation, a read-only root
filesystem, all capabilities dropped, CPU and memory requests and limits, and the probes of
[At a glance](#at-a-glance).

Render a release and apply it:

```sh
just render-manifests sha=<40-hex sha> > release.yaml                                 # base only
just render-manifests sha=<40-hex sha> components=monitoring,canary > release.yaml   # with the canary
kubectl apply --namespace orders --filename release.yaml
```

`render-manifests` writes a generated overlay to `build/render/` and prints the pinned kustomize build:
the image becomes `ghcr.io/<owner>/<repo>:<sha>` (or `repository=<image repository>`), and the
Deployment, its pod template and the Rollout carry the annotation `commit-sha: <sha>`. A SHA shorter
than 40 characters is refused. To keep your own overlay instead, point it at `deploy/kubernetes/base`
and the components, and set the same `images` entry and `commonAnnotations`.

The identity settings come from an optional ConfigMap named `<app>-config` (and secrets from an
optional Secret `<app>-secrets`). Without them the pod does not start, as the service intends while
authentication is on:

```sh
kubectl create configmap <app>-config --namespace orders \
  --from-literal=OIDC_ISSUER=https://idp.example.org/realms/main \
  --from-literal=OIDC_AUDIENCE=<app> \
  --from-literal=OIDC_JWKS_URL=https://idp.example.org/realms/main/protocol/openid-connect/certs
```

The components need their CRDs. Check them before you enable either:

```sh
kubectl get crd rollouts.argoproj.io analysistemplates.argoproj.io podmonitors.monitoring.coreos.com
```

A stock kube-prometheus-stack selects only PodMonitors labelled with its release name. Add the label
in your overlay (it labels every object, which is harmless):

```yaml
labels:
  - pairs:
      release: kube-prometheus-stack   # your Helm release name
```

> [!WARNING]
> A PodMonitor that no Prometheus selects leaves the canary unmeasured, and the `canary-scraped`
> metric then aborts every canary. Check that Prometheus lists the target before the first release.

The AnalysisTemplate's `prometheus-address` argument defaults to
`http://prometheus-operated.monitoring.svc.cluster.local:9090`, the Service the Prometheus Operator
creates for a Prometheus in the `monitoring` namespace. Override it in the Rollout's analysis
arguments, for example for the oss-platform observability plane:

```yaml
patches:
  - target:
      kind: Rollout
    patch: |-
      - op: add
        path: /spec/strategy/canary/analysis/args/-
        value:
          name: prometheus-address
          value: http://openchoreo-observability-prometheus.openchoreo-observability-plane.svc.cluster.local:9091
```

Enabling `canary` on a running base scales the Deployment to 0 in the same apply, while the Rollout's
first pods start: expect a capacity gap of about one pod start-up. Where no policy requires Rollouts,
avoid it in two steps: apply only the Rollout and the AnalysisTemplate from the canary render, wait
until `kubectl argo rollouts status <app>` reports Healthy, then apply the whole render, which scales
the Deployment to 0. Where the platform's production policy applies, the single step is the only one
it admits.

Images on GHCR are private until you change the package's visibility. Make the package public once
(*Package settings → Change visibility*), or let the ServiceAccount pull with a secret:

```yaml
patches:
  - target:
      kind: ServiceAccount
    patch: |-
      - op: add
        path: /imagePullSecrets
        value:
          - name: ghcr-pull
```

## Release evidence

A release is identified by the full 40-character commit SHA, everywhere:

- the image tag: `Publish` pushes `ghcr.io/<owner>/<repo>:<sha>` (and the moving
  `:<.project-version>`), and `org.opencontainers.image.revision` is the same SHA;
- the `commit-sha` annotation the platform's policies read: `deployment/rollout-service` stamps it
  from the image tag, and `just render-manifests` from its `sha=`; a shorter SHA is refused;
- the running service: `GET /health` (anonymous) answers with `version` (from `.project-version`, the
  version source a release commit bumps) and `metadata.buildSha` (the full SHA).

Coverage is published per commit, keyed by the same SHA, for the platform's coverage policy:

| Read path | Where | Access | Lifetime |
|---|---|---|---|
| Commit status | `GET /repos/<owner>/<repo>/commits/<sha>/statuses`: the newest entry with `context` `coverage` that CI posted (see below); its description reads `coverage=87.42% minimum=85%` | anonymous | permanent |
| CI artefact | `test-reports` of the `CI.yml` run for the SHA: `coverage-record.json` (`schemaVersion` 1, with `repository`, `commit`, `coverage`, `minimum` and `generatedAt`) next to coverage.py's `coverage.json` | a token (`gh run download`) | 90 days |

The figure is coverage.py's total for the `app` package over statements and branches (not line
coverage), at two decimals: the same rounding the gate uses, so the record and `just check` never
disagree. The status is `success` when the figure meets the template's gate of 85% and `failure`
otherwise; the platform applies its own minimum (80%) to the same figure. CI writes the record in
`Validate` (`just report-coverage`), even when the gate fails, and the separate `Coverage` job publishes
it (`just publish-coverage`). Pull requests from forks and merge groups publish nothing, and a pull
request whose token cannot write statuses (Dependabot) only warns.

`Validate` runs the tests and every development dependency, so `Coverage` trusts only the figure in
the record: it publishes on the commit and repository its own run tested (`EXPECTED_SHA` and
`GITHUB_REPOSITORY` from the runner), refuses a record that names another commit or repository or
holds a figure outside 0 to 100, and reads the minimum from the checked-out `pyproject.toml`.

Anyone who can write to the repository can also post a `coverage` status, so a reader accepts only a
status whose `creator.login` is `github-actions[bot]` and whose `target_url` is a run of this
repository's CI: `GET /repos/<owner>/<repo>/actions/runs/<run id>` must report `path`
`.github/workflows/CI.yml` and `head_sha` equal to the SHA.

## Canary drills

A drill proves that a faulty release is aborted automatically. It sets `FAULT_EVERY=N`, so every Nth
eligible request answers 500 (see [Observability](OBSERVABILITY.md#fault-injection-for-delivery-drills)),
sends traffic to the canary, and expects the analysis to fail.

On OpenChoreo, override `FAULT_EVERY` for one release in the production release binding
(`ReleaseBinding.spec.workloadOverrides.container.env`, for example `FAULT_EVERY=2`), which starts a
canary; remove the override after the drill. Never change `workload.yaml`, whose checks require `"0"`.

Drill traffic must call a protected route such as `GET /greetings/{name}` with a valid bearer token
whose audience is the app name: a client credentials token from the platform's identity provider
(on oss-platform, ThunderID's automation client). With authentication on, only such requests count
towards `FAULT_EVERY`.

> [!WARNING]
> Anonymous drill traffic receives 401 responses, is never faulted and scores 1, so the faulty
> release would pass the analysis and be promoted.

`METRICS_ENABLED` must stay `true` wherever canary analysis runs: with metrics off, Prometheus cannot
scrape the canary, and the analysis aborts every canary.

The analysis is [`deploy/kubernetes/components/canary/analysistemplate.yaml`](../deploy/kubernetes/components/canary/analysistemplate.yaml),
the same two metrics the platform's ClusterAnalysisTemplate `success-rate` runs from the second canary
step (the indefinite pause at 25%), every 30 seconds after a 60-second delay, each allowed one failed
measurement:

| Metric | Measures | Fails when |
|---|---|---|
| `canary-scraped` | the canary pods whose scrape target is up | 0: Prometheus cannot scrape the canary (metrics off, PodMonitor not selected, wrong port) |
| `success-rate` | 1 minus the canary's 5xx share of `http_requests_total` (1 with no traffic) | below 0.95: the release is faulty |

To tell a scrape failure from a faulty release, look at which metric failed in the AnalysisRun
(`kubectl argo rollouts get rollout <app>`, or the Argo Rollouts dashboard): fix monitoring when
`canary-scraped` failed; the release is at fault when `success-rate` failed.

With `FAULT_EVERY=2` and steady authenticated traffic (about 10 requests per second), the canary
scores 0.5. The first measurement fails at about 60 seconds and the second at about 90 seconds, which
aborts the Rollout about two minutes after the canary starts, and the stable pods take all traffic
again.

On plain Kubernetes with the `canary` component, change the Deployment's pod template to start a canary,
then send authenticated traffic to the Service:

```sh
kubectl set env deployment/<app> FAULT_EVERY=2 --namespace orders   # a new pod template: the Rollout starts a canary
kubectl argo rollouts get rollout <app> --namespace orders --watch   # the analysis fails and the Rollout aborts
kubectl set env deployment/<app> FAULT_EVERY- --namespace orders     # back to the stable pod template
```

## Upgrading tool pins

The platform recipes run their tools from images pinned by tag and digest in one block at the top of
the [justfile](../justfile), with kubeconform's schema locations pinned to commits:

| Pin | Tool | Bump with |
|---|---|---|
| `kustomize_image` | kustomize, for `render-manifests` | any kustomize release |
| `kubeconform_image`, `k8s_schema_version`, `k8s_schema_url`, `crd_schema_url` | kubeconform and its schemas | a newer commit of each schema repository; the Kubernetes version must exist in that commit |
| `occ_image` | the OpenChoreo CLI, for `render-workload` | the platform's OpenChoreo release only, together with the descriptor schema in `tests/unit/platform_integration/schemas/` |
| `promtool_image` | `promtool` from the Prometheus image on `quay.io` | the platform's Prometheus version |

To bump one, take the new tag's digest (for example `docker buildx imagetools inspect <image>:<tag>`),
replace the tag and the digest together, and run:

```sh
just check              # the pin format test and every unit-tier contract
just check-manifests    # renders, kubeconform, promtool and tests/manifests with the new pin
```

Dependabot does not bump these pins: `occ` must move in lockstep with the platform, and the schema
locations are commits, not images.

___

[Back to the README](../README.md) · [Observability](OBSERVABILITY.md)

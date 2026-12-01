# Proposal: add-platform-integration

## Why

After `rebuild-template`, a generated service builds, tests, scans and publishes an image, and it
already exposes `/metrics` and a deterministic `FAULT_EVERY` switch. The oss-platform IDP still cannot
take it to production without hand work. OpenChoreo needs the service's workload description, the
portal and `osp` need an owning team, the Gatekeeper coverage policy needs a `commit-sha` annotation
backed by a published coverage figure, and the canary analysis needs proof that the service's
metrics produce the success rate it computes, including under the authentication the service
enforces. Each generated repository should carry this contract from its first commit, so that
`osp app create` produces a service that reaches production through the golden path with no manual
edits once the platform-side items marked blocking in `design.md` D11 are resolved, while the same
repository still deploys to any Kubernetes cluster without OpenChoreo.

## What Changes

- Add an OpenChoreo workload descriptor, `workload.yaml`, in the upstream "bring your own image"
  format that `occ workload create --descriptor` and `osp` read: one HTTP endpoint on port 8080, the
  drill switch `FAULT_EVERY`, `METRICS_ENABLED` (a canary prerequisite that must stay on) and
  `OIDC_AUDIENCE` set to the app name, so the platform has to supply only `OIDC_ISSUER` and
  `OIDC_JWKS_URL` per environment. `just render-workload` renders the Workload with the same pinned
  `occ` v1.3.3 the platform uses.
- Add ownership files in the formats `osp` writes: a Backstage `catalog-info.yaml` whose
  `spec.owner` is `group:default/<team>` (team names follow the platform's team rule), and a
  `.github/CODEOWNERS` default rule listing the team's GitHub logins. `just set-owner` makes the
  same edit locally for users without `osp`.
- Fix the release evidence the platform reads: rendered manifests carry `commit-sha` equal to the
  image's full 40-character SHA tag, and CI publishes a per-commit coverage record, both as a
  `coverage` commit status and as `coverage-record.json` in the `test-reports` artefact, with the
  coverage gate and the record using the same two-decimal precision.
- Prove the canary analysis signal: a contract test shows a `/metrics` scrape yields exactly the
  success rate the platform's `success-rate` analysis computes (0.5 with `FAULT_EVERY=2` and
  authenticated traffic, 1 without faults), and that anonymous drill traffic is never faulted.
- Add plain Kubernetes manifests: a kustomize base (ServiceAccount, Deployment, Service) that meets
  the platform's admission rules (non-root UID 65534, no privilege escalation, `RuntimeDefault`
  seccomp, all capabilities dropped, read-only root filesystem, requests, limits and probes), plus
  opt-in components `monitoring` (PodMonitor) and `canary` (Argo Rollout with `workloadRef`, an
  AnalysisTemplate that copies the platform's two metrics, a `canary-scraped` guard and the
  NaN-safe `success-rate` query, both unit-tested with `promtool`, and a kustomize name-reference
  configuration so user overlays can rename objects). `just render-manifests` stamps the image and
  `commit-sha`; `just check-manifests` renders and validates every combination in CI with hardened,
  mostly offline tool containers.
- Recipes take `key=value` arguments through `[positional-arguments]` and a shared parser, as the
  template's bootstrap recipe already does.
- Pure-Python contract tests for all of the above run in the unit tier, so `just check` stays free
  of containers and network access, and they stay green in generated repositories.
- Document the contract in `docs/PLATFORM.md`, linked from both READMEs, and three ADRs; make the
  canary AnalysisTemplate the only copy of the analysis queries in the repository.

No **BREAKING** changes: everything is additive to the `rebuild-template` baseline.

## Capabilities

### New Capabilities

- `platform-integration`: the contract between a generated service and a hosting platform: the
  OpenChoreo workload descriptor, ownership records, release identity and coverage evidence, the
  canary analysis signal and portable Kubernetes manifests that meet the platform's admission rules.

### Modified Capabilities

None. The `service-runtime`, `quality-gates`, `container-image`, `delivery-pipeline` and
`template-bootstrap` capabilities introduced by `rebuild-template` are not yet archived. This change
relies on their requirements as written (port 8080, health paths, metric names, `FAULT_EVERY` and its
eligibility rule, authentication, the full-SHA image tag, the coverage report, the bootstrap rename)
and only adds requirements under `platform-integration`. It extends their files (CI workflow,
justfile, coverage configuration, bootstrap manifest, README template, observability guide) without
changing their stated behaviour.

## Out of scope

- The OpenChoreo Project and Component. `osp` creates them through the OpenChoreo API with the
  platform's golden-path component type, so the repository carries no Component manifest and no
  platform placement (namespace, project, component type).
- Platform-side objects and decisions: the ClusterComponentType that renders a Rollout in
  production and how it chooses the container port, the Gatekeeper templates, constraints and their coverage and scan
  data, the platform's AnalysisTemplate and monitors, Prometheus itself, who supplies `OIDC_ISSUER`
  and `OIDC_JWKS_URL`, and how drill traffic obtains a token (oss-platform `add-openchoreo-core`,
  `add-policy-guardrails`, `add-progressive-delivery`, `add-observability`, `add-osp-cli`,
  `add-capstone-demo`). This change publishes what they consume and records the contract in
  `design.md` D11.
- Calling the OpenChoreo API from GitHub Actions. The platform is reachable only over ssh from the
  workstation, so registration and releases are pulled by `osp`, not pushed by CI.
- CVE scan records for the platform's CVE policy (they come from oss-security-workflows), Helm charts,
  GitOps repositories, traffic routers and service meshes.

## Impact

- New files: `workload.yaml`, `catalog-info.yaml`, `deploy/kubernetes/**`,
  `scripts/platform_integration/{common,ownership,coverage_status,render}.py`, `docs/PLATFORM.md`,
  three ADRs, `tests/unit/platform_integration/*` (including schema and fixture files) and
  `tests/manifests/*`.
- Changed files: `justfile` (a tool-pin block and the `platform` recipes `render-workload`,
  `render-manifests`, `check-manifests`, `set-owner`, `report-coverage`, `publish-coverage`),
  `.github/workflows/CI.yml` (coverage record and manifest checks in `Validate`, a new `Coverage` job
  that alone holds `statuses: write`), `.github/CODEOWNERS` (one explanatory comment), the bootstrap
  manifest (new files added), `README.md` and `.github/template/README.md.tmpl` (link to
  `docs/PLATFORM.md`, `tests/manifests/` in the project structure), `docs/OBSERVABILITY.md` (its note
  on the canary analysis now links the AnalysisTemplate), `docs/CONTRIBUTING.md` (recipe table rows,
  the manifests tier), `AGENTS.md` (inventory and validation order), `docs/TEMPLATE.md` and
  `docs/adr/README.md` (new ADRs start at `011`; index rows),
  `.github/actions/setup-env/action.yml` (an `install-uv` input, so a job can install only `just`),
  `pyproject.toml` (dev dependencies `ruamel.yaml` 0.19.1, `jsonschema` 4.26.0 and its type stubs
  `types-jsonschema` 4.26.0.20261006 for mypy's strict mode; `precision = 2` for coverage).
- No new runtime dependency. Tool images pinned by tag and digest: kustomize v5.8.3, kubeconform
  v0.8.0, OpenChoreo CLI v1.3.3, Prometheus v3.15.1 from `quay.io` (for `promtool`).
  `just check-manifests` needs a container runtime and network access to the pinned schemas;
  `just check` does not.
- Cross-repository: oss-platform must read the contract in `design.md` D11. One row stays blocking:
  the long-term owner of `OIDC_ISSUER` and `OIDC_JWKS_URL` (interim: `osp`). Task 1.3 confirmed every
  row against the merged oss-platform specs; the earlier `port` parameter mismatch is gone, and three
  platform-side mismatches remain: the golden-path type sets no readiness timeout, which a service
  with dependency checks needs (M1); `add-capstone-demo`'s identity fallbacks edit `workload.yaml` in
  ways the descriptor checks reject (M2); and the type's external route forwards the anonymous
  `/metrics` (M3, found in review). This build may not write to other repositories, so their issue
  texts are in the implementation pull request, and the Workflow follow-up in `tasks.md` files them.
- Order: `osp`'s bootstrap wait reads `catalog-info.yaml`, so this change must be merged before
  oss-platform `add-osp-cli` creates its smoke repository or runs its live checks.

## Sources

- OpenChoreo v1.3 documentation (openchoreo.dev/docs): Workload Descriptor, External CI Integration,
  Deploy a Prebuilt Container Image, Backstage Entity Ownership, Catalog Sync, Deploy and Promote;
  `occ workload create`, the descriptor converter and `api/v1alpha1/workload_types.go` at tag v1.3.3
  of github.com/openchoreo/openchoreo.
- Argo Rollouts v1.10 documentation (argo-rollouts.readthedocs.io): Migrating to Rollouts
  (`workloadRef`), Analysis, Prometheus provider, Kustomize integration
  (`docs/features/kustomize/rollout-transform.yaml` at v1.10.2).
- Prometheus Operator API reference for `PodMonitor` (prometheus-operator.dev).
- Backstage descriptor format for `catalog-info.yaml` (backstage.io/docs/features/software-catalog/descriptor-format).
- coverage.py configuration reference (`[report] precision`, `fail_under`) (coverage.readthedocs.io).
- just manual, "Positional arguments" (just.systems/man).
- GitHub REST API "Commit statuses" and GitHub docs "About code owners" (docs.github.com).
- Kubernetes Pod Security Standards, Restricted profile (kubernetes.io/docs/concepts/security/pod-security-standards).

# Design: add-platform-integration

## Context

See `proposal.md` for the motivation and `specs/platform-integration/spec.md` for the requirements.

**Baseline this change builds on** (`rebuild-template`, implemented first in this repository; its
requirements are relied on, not restated):

- `src/app` package, settings from the environment only (`PORT` default 8080, `METRICS_ENABLED`,
  `FAULT_EVERY`, `AUTH_ENABLED` default true, `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`,
  `OTEL_EXPORTER_OTLP_ENDPOINT`). With `AUTH_ENABLED=true` the service refuses to start without
  `OIDC_ISSUER` and `OIDC_AUDIENCE`. It reads keys from `OIDC_JWKS_URL` when set and otherwise from
  the issuer's discovery document.
- `/health` (body with `version` from `BUILD_VERSION`, which CI fills from `.project-version`, and
  `metadata.buildSha`), `/health/liveness`, `/metrics` with `http_requests_total{method,route,status}`,
  `http_request_duration_seconds{method,route}` and `app_build_info{version,revision}`. Operational
  paths are neither counted nor faulted.
- `FAULT_EVERY=N` answers every Nth **eligible** request per process with 500 and
  `error.code=FAULT_INJECTED`. A request is eligible when it passed authentication and is not on the
  anonymous allow-list; the fault middleware sits inside the auth middleware, so a request rejected
  with 401 is counted in `http_requests_total` but never faulted. Demo resource `GET /greetings/{name}`.
- Image runs as `65534:65534`, `EXPOSE 8080`, `ENV PORT=8080`, starts with a read-only root
  filesystem, all capabilities dropped and `no-new-privileges`; published tags are
  `ghcr.io/<owner>/<repo>` (lower-cased) `:<full 40-hex SHA>` plus `:<.project-version>`;
  `org.opencontainers.image.revision` is the full SHA.
- `just test-app` writes `build/reports/coverage.json` (`--cov=app --cov-branch`,
  `[tool.coverage.report] fail_under = 85`, no `precision` set). `just check` runs `check-format`,
  `check-lint`, `check-types`, `check-openapi` and `test-app` in that order, and needs neither
  containers nor network beyond the package index.
- `CI.yml` jobs `Validate` (`just check`, uploads `build/reports/` as `test-reports`), `Build`,
  `Security`, `Publish` and `Docs` (main only); every job sets `permissions`, `timeout-minutes`,
  `runs-on: ubuntu-26.04` and `defaults.run.shell: bash`; third-party actions pinned by SHA; every
  `run:` in `CI.yml` is one `just` invocation, optionally appended to `$GITHUB_OUTPUT` or
  `$GITHUB_STEP_SUMMARY`; contract tests enforce this. The toolchain comes from
  `./.github/actions/setup-env`, the single source of the uv and just pins, with an
  `install-python` input.
- Documentation contracts: every recipe has a row in the `docs/CONTRIBUTING.md` recipe table and
  every ADR a row in the `docs/adr/README.md` index (header table, fixed sections, under 100 lines);
  `docs/*.md` files open with a table of contents and end with a `___` footer.
  `docs/OBSERVABILITY.md` documents the metric contract with one example alert rule and says the
  canary analysis query belongs to the platform, without a copy or a link.
- justfile: `set shell := ["bash", "-euo", "pipefail", "-c"]`, `app_name := "fastapi-app-template"`,
  `runtime` (from `CONTAINER_RUNTIME`, otherwise docker then podman), recipes grouped with
  `[group('…')]` and a one-line comment each. Recipes that take `key=value` arguments use
  `[positional-arguments]` with `*args` and let the script parse them (`bootstrap-template` is the
  precedent), because just passes `sha=abc` to a named parameter as the literal string `sha=abc`.
- Bootstrap (`scripts/bootstrap.py`, run by `just bootstrap-template name=… owner=… description=…`
  and the `BOOTSTRAP` workflow) rewrites `u-ways/fastapi-app-template` and then `fastapi-app-template`
  only in the files matched by the `replace_in` globs of `.github/template/bootstrap.json`, replaces
  the template description with per-file-type escaping (TOML basic string, JSON or plain), points
  CODEOWNERS at the code owner, renders `README.md` from `.github/template/README.md.tmpl`, strips
  `# >>> template-only` blocks, deletes `.github/template/`, the bootstrap script and its tests and
  `openspec/`, and fails if the template name is left anywhere else. Tests that need the manifest skip
  when it is absent (`test_repository_contract.py` is the precedent).
- Unit tests build the app with `create_app(settings)` (`app.main`), mint RSA and EC tokens with
  `tests/support/tokens.py` and stub JWKS URLs with respx. The local compose stack sets
  `OIDC_AUDIENCE=<app>`.

**As built (spike 1.1, checked against `main` at `cb1d752` on 2026-12-01; `just check` green there).**
Every bullet above holds, with these precisions, which the implementation follows:

- `just test-app` writes `build/reports/coverage.json`; `[tool.coverage.report]` in `pyproject.toml`
  holds `fail_under = 85`, `show_missing` and `skip_covered`, and no `precision`. `PORT` defaults to
  8080 in `app.settings`; the `Dockerfile` has `EXPOSE 8080` and `PORT=8080` in its runtime `ENV`.
- The bootstrap manifest is `.github/template/bootstrap.json` (JSON). Its glob matcher
  (`scripts/bootstrap.py` `matches`) matches `*` within one directory level only, and `<dir>/**/<name
  glob>` at any depth, so `deploy/kubernetes/**` would match nothing below `base/`: the glob this
  change adds is `deploy/kubernetes/**/*.yaml`.
- Template-only tests skip with `pytest.mark.skipif(not is_template(), ...)` from
  `tests/support/repository.py`; the unit tier's autouse fixture changes into a temporary directory,
  so tests read repository files through `ROOT`, never the working directory.
- `Validate` (job id `validate`) already exposes `outputs.coverage` from a `Read the coverage` step
  (`just show-coverage`), and summarises it after the `test-reports` upload, which already runs with
  `if: ${{ !cancelled() }}`. The new `coverage-record` output sits next to it.
- The CI contract test (`tests/unit/test_repository_contract.py`, `_JUST_STEP`) accepts only bare
  `key=value` words after the recipe name, so it refused `"sha=$COVERAGE_SHA"`: it now also accepts a
  double-quoted `"key=$NAME"` word, and still refuses command substitution.
- `./.github/actions/setup-env` reads the uv version from the `Dockerfile`, installs uv with
  `astral-sh/setup-uv`, Python only when `install-python` is `"true"`, and `just` 1.59.0 from a
  checksum-verified release archive (`JUST_VERSION`), the single just pin.
- The justfile's `runtime` variable honours `CONTAINER_RUNTIME`; its groups are `development`,
  `application`, `image`, `deployment`, `delivery`, `repository` and `template`; `platform` is new.
- `GET /greetings/{name}` is the demo route. With `AUTH_ENABLED=false` every non-operational request
  is eligible for `FAULT_EVERY` (`app.faults` counts all requests that reach it).
- `scripts/` had no `__init__.py`; this change adds one, so `python -m scripts.platform_integration.<module>`
  and mypy see one module name per file.

**Platform facts** (oss-platform specs in flight on 2026-12-01, OpenChoreo v1.3.3 source and docs):

- OpenChoreo deploys a prebuilt image from a `Component` plus a `Workload` (`container.image`,
  `endpoints`, `env`). The developer-owned part is the upstream **workload descriptor**
  (`workload.yaml`), converted by `occ workload create --descriptor`. Verified on 2026-12-01 with the
  pinned `occ` v1.3.3 image: without `--mode` the conversion prints the Workload and makes no API
  call, it runs with `--network none` and a read-only root filesystem (with a tmpfs `/tmp`), it
  rejects an invalid visibility with exit 1, it silently ignores unknown keys, and Workload env
  entries use `key` (not `name`) and `value`.
- `osp` (oss-platform `add-osp-cli` D4, D6, D7, D11) creates the repository from the template on
  GitHub (no clone, no local bootstrap), creates the Component with component type
  `deployment/rollout-service` (`OSP_COMPONENT_TYPE` default), sets `parameters.port` from the
  descriptor's `http` endpoint, and creates the Workload through the OpenChoreo API from the
  workstation. It converts `workload.yaml` itself (endpoints and `configurations.env`, `name` to
  `key`), appends `OIDC_ISSUER`, `OIDC_AUDIENCE` and `OIDC_JWKS_URL` only when the descriptor does
  not set them, and writes no `commit-sha`. It edits `catalog-info.yaml` `spec.owner` and
  `github.com/project-slug` and the `*` rule of `.github/CODEOWNERS`. It waits for
  `.github/workflows/BOOTSTRAP.yml` to disappear and for the `CI.yml` run and its `Publish` job.
  GitHub Actions cannot reach the platform: everything is pulled by `osp`.
- `deployment/rollout-service` (`add-progressive-delivery` D10, spec "Container port comes from the
  workload's HTTP endpoint") has no port parameter: it takes the container port, the probe port and
  the scrape port from the Workload's single HTTP endpoint and rejects an endpoint whose `port`
  differs from its `targetPort`. It derives `commit-sha` from its `commitSha` parameter, otherwise
  from an image tag of exactly 40 lower-case hex characters. It sets no probe `timeoutSeconds` and no
  `terminationGracePeriodSeconds`, so Kubernetes' defaults (1 s and 30 s) apply. Its production
  analysis is the ClusterAnalysisTemplate `success-rate` with two metrics, a `canary-scraped` guard
  and the NaN-safe success rate (D4).
- Gatekeeper (`add-policy-guardrails`) polices namespaces labelled
  `openchoreo.dev/environment=staging|production`, and `verify-policies` reports any such namespace
  not named `dp-*`. The coverage policy looks up the `commit-sha` annotation in a static map
  (minimum 80); the root policy denies an unset or zero `runAsUser`; production needs a Rollout or a
  Deployment at `replicas: 0` behind `workloadRef`.
- Prometheus (`add-observability` Context, D1 and D2) is OpenChoreo's metrics module (Prometheus
  Operator), reachable in the cluster at
  `http://openchoreo-observability-prometheus.openchoreo-observability-plane.svc.cluster.local:9091`,
  and selects every PodMonitor and ServiceMonitor in every namespace, no `release` label needed.
  `add-progressive-delivery` D4 uses the same address.
- Teams (`add-team-tenancy`): a team name is 2 to 24 characters of lowercase letters, digits and
  single hyphens, starting with a letter and ending with a letter or digit; a team has 1 to 10 code
  owners; `platform` is a seeded team.
- The capstone (`add-capstone-demo` D8, D10, D15, S7, S11) reads `test-reports/coverage.json`
  (`totals.percent_covered`, rounded down to one decimal) from the CI artefact with
  `gh run download` and keys it by the full SHA; drives drill traffic as a load loop of about 10
  requests per second to `GET /greetings/capstone` with a client-credentials token from ThunderID's
  `oss-platform-automation` client; and needs a release identity in responses and a version source
  file. Its identity fallbacks write `OIDC_AUDIENCE` or `OIDC_JWKS_URL` into the demo repository's
  `workload.yaml` (D11 discusses this).
- OpenChoreo v1.3.3 templating exposes only `workload.container.{image,command,args}` and
  `workload.endpoints` to a ComponentType (`internal/pipeline/component/context/types.go`), not the
  Workload's annotations or `spec.source`; CEL `ext.Strings()` is enabled
  (`internal/template/custom_functions.go`). This shapes decision D4.

## Goals / Non-Goals

**Goals:**

- One developer-owned, platform-neutral descriptor per service, valid for the exact `occ` the
  platform pins, carrying every value that is the same in all environments (including the token
  audience), so the platform only adds environment-specific values.
- Ownership edits compatible with `osp`: for the same team and owners, `just set-owner` and `osp`
  produce identical `spec.owner` values and identical CODEOWNERS bytes (`osp` additionally maintains
  `github.com/project-slug`).
- A release identity (full SHA) and coverage evidence the platform can read without credentials
  on the server.
- Plain manifests that pass the platform's admission rules unchanged, plus an opt-in canary that is
  the template-side reference for the platform's `workloadRef` fallback.
- Every new contract has a test: pure Python in `just check`, container-based in
  `just check-manifests` (CI `Validate`). Every unit test stays green in generated repositories.

**Non-Goals:**

- No new service behaviour: metrics, authentication and the fault switch are `rebuild-template`'s;
  this change only proves the signal they produce.
- No OpenChoreo Component manifest, namespace, project or component type in the repository.
- No Helm chart, no GitOps repository, no traffic router, no NetworkPolicy in the base.

## Decisions

### D1. The repository carries only OpenChoreo's workload descriptor

`workload.yaml` at the repository root (the upstream default location, `appPath` `/`) is the only
OpenChoreo file. Registration objects belong to the platform.

- **A `deploy/openchoreo/component.yaml` in the repository** lost: `osp` creates the Component
  through the API with the platform's golden-path type and owner, so a repository copy would be a
  second ownership record that `osp app owner set` never updates, and it would hard-code a platform
  component type name into every generated service.
- **OpenChoreo's build plane building from source** lost: CI already builds once, runs
  `security.yml` and publishes; the server must never hold GitHub credentials; building twice breaks
  "built once, promoted".

The descriptor, exactly:

```yaml
# OpenChoreo workload descriptor (upstream format). Read by `osp` and by
# `occ workload create --descriptor`. Only environment-independent values belong here;
# the platform adds the image, placement, OIDC_ISSUER, OIDC_JWKS_URL and overrides.
apiVersion: openchoreo.dev/v1alpha1
metadata:
  name: fastapi-app-template
endpoints:
  - name: http
    displayName: HTTP API
    type: HTTP
    port: 8080
    visibility:
      - external
    schemaFile: docs/api/openapi.json
configurations:
  env:
    - name: FAULT_EVERY
      value: "0"
    - name: METRICS_ENABLED
      value: "true"
    - name: OIDC_AUDIENCE
      value: fastapi-app-template
```

`schemaFile` points at the committed OpenAPI document so `occ` embeds it (verified on 2026-12-01:
the Workload gets `schema.type: openapi` with the file's content) and the portal shows the API; `osp`
ignores the field today, which is harmless.

`OIDC_AUDIENCE` is the app name in every environment and is not a URL, so it belongs here; the
bootstrap renames it with the rest of the file, and `osp` keeps it because it only appends identity
settings the descriptor lacks. That leaves exactly two identity settings for the platform: the
issuer and an in-cluster JWKS URL (D11).

`METRICS_ENABLED` is declared so the canary prerequisite is visible in every Workload. It is not a
drill switch: with metrics off `/metrics` answers 404, the canary's `up` series is 0 and the
analysis's `canary-scraped` guard (D7) aborts every canary; without that guard the NaN-safe query
would see no series and pass every canary. It must stay `true` wherever canary analysis runs (D11,
`docs/PLATFORM.md`).

### D2. Two layers of descriptor validation

- **Unit tier** (`tests/unit/platform_integration/test_workload_descriptor.py`, in `just check`): a
  JSON Schema in `tests/unit/platform_integration/schemas/workload-descriptor.schema.json`,
  transcribed from the `WorkloadDescriptor` Go structs in `internal/occ/resources/workload/converter.go`
  at v1.3.3, with `additionalProperties: false` at every level (the upstream parser ignores unknown
  keys, so a typo such as `endpoint:` would otherwise vanish). Plus these rules:
  - exactly one endpoint, `http`/`HTTP`/8080 with `external`;
  - each env name at most once: `occ` v1.3.3 keeps every entry and Kubernetes applies the last, so a
    second `FAULT_EVERY: "2"` after the checked first one would turn the drill on everywhere (found in
    review);
  - no environment-specific literal: a value matching `^[a-z][a-z0-9+.-]*://` (any URL scheme) or
    `^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+:[0-9]{1,5}$` (a dotted host name with a port), after surrounding
    whitespace is stripped, is rejected;
  - names ending in `_TOKEN`, `_PASSWORD` or `_SECRET` only via `valueFrom.secretKeyRef` and with no
    literal `value` (the schema allows an empty `valueFrom` or one with `path`, and both keys together;
    it stays a faithful transcription, so this rule closes the gap);
  - `FAULT_EVERY="0"`, `METRICS_ENABLED="true"` and `OIDC_AUDIENCE` equal to `metadata.name`;
  - `schemaFile` exists.
- **Real converter** (`just render-workload`, also run by `just check-manifests`): the pinned
  `ghcr.io/openchoreo/openchoreo-cli:v1.3.3` image, the same version `osp` installs on the
  workstation.

```text
just render-workload image=<ref>
  -> [positional-arguments] uv run --locked python -m scripts.platform_integration.render workload "$@"
  -> parse key=value (allowed: image; default: the HEAD image)
  -> {{runtime}} run --rm --network none --read-only --tmpfs /tmp --cap-drop ALL \
       --security-opt no-new-privileges -u <uid>:<gid> -e HOME=/tmp -v <repo>:/work:ro -w /work \
       <occ_image> workload create --descriptor workload.yaml -n default -p <app> -c <app> --image <ref>
```

`<app>` and the default image (`ghcr.io/` + lower-cased `github.com/project-slug` + `:` + `git
rev-parse HEAD`) are read from `catalog-info.yaml` by `scripts/platform_integration/common.py`, so
the bootstrap rename covers them; a unit test asserts that the justfile's `app_name`,
`catalog-info.yaml` `metadata.name`, `workload.yaml` `metadata.name` and its `OIDC_AUDIENCE` agree.
Namespace and project are placeholders for rendering only; the real ones are the platform's. The
hardened `run` flags were verified on 2026-12-01 for occ, kustomize and promtool.

### D3. Ownership files compatible with what `osp` writes

`catalog-info.yaml` (new; template defaults shown, bootstrap renames the slug and name):

```yaml
apiVersion: backstage.io/v1alpha1
kind: Component
metadata:
  name: fastapi-app-template
  annotations:
    github.com/project-slug: u-ways/fastapi-app-template
  tags: [python, fastapi]
spec:
  type: service
  lifecycle: experimental
  owner: group:default/platform
```

No `metadata.description`. The bootstrap would fill it with the free-text repository description
using "plain" escaping, which is unsafe in YAML: `Orders API: v2` is a parse error, `#1 orders`
becomes a comment and an empty description becomes null, after which `just check` and `osp`'s
bootstrap wait both fail. The field is optional in Backstage, and the OpenChoreo portal shows the
description `osp` sets on the Component.

- **A double-quoted description plus a YAML escape mode in the bootstrap** lost: it changes the
  bootstrap's behaviour for every YAML file to carry one optional field nobody reads.

`.github/CODEOWNERS` (created by `rebuild-template`) keeps its form: comments, then a first rule
`* @u-ways`; the bootstrap turns it into `* @<owner>`; `osp` replaces the owners of that rule with the
team's code owners.

`scripts/platform_integration/ownership.py` (behind `just set-owner team=… owners="…"`) makes the
same edit as `osp` (`add-osp-cli` D11), apart from the project slug:

- `catalog-info.yaml`: ruamel.yaml round-trip, only `spec.owner` changes (name drift is caught by
  the name agreement test of D2, not by the recipe).
- `.github/CODEOWNERS`, line by line, keeping blank lines, comments, other rules, indentation,
  separators, trailing comments and the newline style: the first rule's owners become the given
  owners, de-duplicated case-insensitively with the first spelling kept. With no `*` rule, `* <owners>`
  is inserted after the leading block of comments and blank lines. A `*` rule that is not the first
  rule, or a second `*` rule, is an error, because moving it changes which owners apply.
- Validation first: team `^(?=.{2,24}$)[a-z](?:-?[a-z0-9])+$` (the team-tenancy rule: 2 to 24
  characters, starts with a letter, single hyphens, ends with a letter or digit); 1 to 10 owners after
  de-duplication, each `@?login` with GitHub's login rule
  `^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$`, or `org/team`. Then both files are written
  to temporary siblings and renamed, so a failure leaves both untouched.
- The unit test vectors live in `tests/unit/platform_integration/fixtures/ownership/` as
  input/argument/expected triples, so `osp`'s tests can reuse them.

Which record is authoritative: the OpenChoreo portal shows the owner from the Component annotation
`osp` sets. `catalog-info.yaml` is read by `osp` (`validate`, the bootstrap wait, ownership edits) and
by stand-alone Backstage instances; it must not be registered as a location in the OpenChoreo
portal, which would create a second `component:default/<app>`.

- **Placeholder tokens such as `{{team}}`** lost: the template must be a working project with its
  real identity, and the bootstrap rejects unrendered tokens.
- **A team comment header in CODEOWNERS** lost: `osp` does not maintain it, so it would go stale on
  the first transfer.
- **Default owner `group:default/openchoreo-users`** (the portal's fallback) lost: `platform` is a
  seeded team in `add-team-tenancy` and owns the template.
- **A `links` entry to the Pages site** lost: the bootstrap rewrites only the slug and the name, so a
  `u-ways.github.io` host would stay wrong in repositories of other owners.

### D4. Release identity is the full SHA, and the tag carries it

The image tag, the OCI revision label and the `commit-sha` annotation are the same 40-hex SHA.
`just render-manifests` refuses anything shorter. On OpenChoreo the template guarantees that
`workload.container.image` ends in `:<sha>`, and `deployment/rollout-service` stamps `commit-sha`
from an image tag of exactly 40 lower-case hex characters (with CEL `ext.Strings`), so no extra
field is needed; `osp` writes no `commit-sha` of its own and leaves the type's `commitSha`
parameter unset (agreed). This only holds for `deployment/rollout-service`; a Component on
another type gets no `commit-sha` and is denied by the coverage policy in staging and production.

In responses, the release is identified by `/health` (anonymous): `version` is `BUILD_VERSION`
(the `.project-version` file, which is the version source a release commit bumps) and
`metadata.buildSha` is the full SHA.

- **Short SHA (12 characters, as in the course data)** lost: ambiguous over time and different from
  the tag and the OCI label, so lookups would need a second key format.
- **`Workload.spec.source.commit`** (set by `occ --source-commit` or `osp`) lost as the carrier: not
  visible to ComponentType templates in v1.3.3. `osp` still sets it for OpenChoreo's delivery
  insights.

### D5. Coverage evidence: a commit status and a CI artefact

`[tool.coverage.report]` gains `precision = 2`, so coverage.py's own gate compares
`round(total, 2)` with `fail_under` and the gate, the terminal report and the record use the same
two-decimal figure. Without it, a run at 84.6% would pass `just check` (rounded to 85) while the
record said 84.60 and `failure`.

`scripts/platform_integration/coverage_status.py report` reads `build/reports/coverage.json`
(`totals.percent_covered`), the gate and precision from `[tool.coverage.report]` in `pyproject.toml`
(`tomllib`), the repository slug from `GITHUB_REPOSITORY` or `catalog-info.yaml`, and the SHA from
`sha=` (default `git rev-parse HEAD`). It writes `build/reports/coverage-record.json`:

```json
{"schemaVersion": 1, "repository": "u-ways/orders-api",
 "commit": "<40-hex>", "coverage": 87.42, "minimum": 85,
 "generatedAt": "2026-12-01T09:00:00Z"}
```

`coverage` is coverage.py's `percent_covered` for the `app` package, which with `--cov-branch`
combines statements and branches; it is not line coverage. The state is `success` when
`round(total, precision) >= minimum` (coverage.py's `fail_under` rule), otherwise `failure`.

`coverage_status.py publish` uses only the standard library (the module imports nothing outside it
at load time; `report` imports `common.py` lazily) and runs as
`python3 -I scripts/platform_integration/coverage_status.py publish`. Its test runs a copy with
`-I -S` (no site-packages, not even the virtual environment's) and proves that a copy importing
`yaml` fails there. It posts to
`POST {GITHUB_API_URL}/repos/<GITHUB_REPOSITORY>/statuses/<EXPECTED_SHA>` with
`Authorization: Bearer $GH_TOKEN`: `context: coverage`, `state: success|failure`,
`description: coverage=87.42% minimum=85%`, `target_url` the run URL from `GITHUB_SERVER_URL`,
`GITHUB_REPOSITORY` and `GITHUB_RUN_ID`. The record comes from `Validate`, which ran the tests and
every dev dependency, so `publish` trusts only its figure (found in review): it refuses a record whose
`commit` differs from `EXPECTED_SHA` (the head SHA the run tested, set by `CI.yml`) or whose
`repository` differs from `GITHUB_REPOSITORY` (ignoring case), refuses NaN, Infinity, booleans and
figures outside 0 to 100, matches the SHA and slug with `re.fullmatch`, and takes `minimum` from the
checked-out `pyproject.toml`, not from the record. A compromised test run can still overstate the
figure for the commit it tested, but cannot put a status on another commit. When
`COVERAGE_STATUS_OPTIONAL=true` (pull requests) an HTTP 403 is a warning, so Dependabot's restricted
token does not fail the run; on `main` it is an error. When no record exists it prints a
`::warning::` and exits 0 (a local run; CI skips the job, D10).

Two supported read paths, both keyed by the full 40-hex SHA, which is also the image tag:

| Path | Where | Access | Lifetime |
|---|---|---|---|
| Commit status | `GET /repos/{owner}/{repo}/commits/{sha}/statuses`, newest first, first `context == "coverage"` with `creator.login == "github-actions[bot]"` and a `target_url` run whose `path` is `.github/workflows/CI.yml` and `head_sha` is the SHA, parse `coverage=(\d+\.\d{2})%` | anonymous | permanent |
| CI artefact | `test-reports` of the `CI.yml` run for the SHA, file `coverage-record.json` (`schemaVersion` 1) | token (`gh run download`) | 90 days |

The platform copies the value into its coverage map, keyed by the full SHA, through its own pull
request or its lab data recipe.

- **OCI label on the image** lost: `Build` and `Validate` run in parallel; a label would serialise
  them and tie image identity to one test run.
- **OCI referrer artefact (oras)** lost: an extra pinned tool on both sides for one number.
- **Workflow artefact as the only path** lost: downloads need a token and artefacts expire; it stays
  as the second path because the capstone already reads it.
- **JSON on GitHub Pages** lost: each `Docs` deployment replaces the whole site, so history is lost.
- **Check run** lost: needs `checks: write` and a richer API for no gain.

### D6. Kustomize base plus opt-in components

```text
deploy/kubernetes/
  base/
    kustomization.yaml       # labels app.kubernetes.io/name (includeSelectors), resources below
    serviceaccount.yaml      # automountServiceAccountToken: false
    deployment.yaml          # image: app-image, replicas: 2
    service.yaml             # ClusterIP, port 80 -> targetPort http
  components/
    monitoring/
      kustomization.yaml     # kind: Component
      podmonitor.yaml
    canary/
      kustomization.yaml     # kind: Component; patch Deployment replicas -> 0; configurations
      kustomizeconfig.yaml   # nameReference for workloadRef.name and templateName
      rollout.yaml
      analysistemplate.yaml
```

Deployment pod template (abridged; every value is asserted by tests):

```yaml
spec:
  serviceAccountName: fastapi-app-template
  automountServiceAccountToken: false
  terminationGracePeriodSeconds: 30          # > SHUTDOWN_GRACE_SECONDS (15)
  securityContext:
    runAsNonRoot: true
    runAsUser: 65534
    runAsGroup: 65534
    seccompProfile: {type: RuntimeDefault}
  containers:
    - name: app
      image: app-image
      ports: [{name: http, containerPort: 8080}]
      envFrom:
        - configMapRef: {name: fastapi-app-template-config, optional: true}
        - secretRef: {name: fastapi-app-template-secrets, optional: true}
      securityContext:
        allowPrivilegeEscalation: false
        privileged: false
        readOnlyRootFilesystem: true
        capabilities: {drop: [ALL]}
      resources:
        requests: {cpu: 100m, memory: 128Mi}
        limits: {cpu: 500m, memory: 256Mi}
      startupProbe:   {httpGet: {path: /health/liveness, port: http}, periodSeconds: 2, timeoutSeconds: 2, failureThreshold: 30}
      livenessProbe:  {httpGet: {path: /health/liveness, port: http}, periodSeconds: 10, timeoutSeconds: 2, failureThreshold: 3}
      readinessProbe: {httpGet: {path: /health, port: http}, periodSeconds: 5, timeoutSeconds: 3, failureThreshold: 3}
```

No `/tmp` volume: `rebuild-template` proves a fully read-only run. Identity settings come from the
optional ConfigMap (`OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`); without them the pod fails
closed, as the service contract intends, and `docs/PLATFORM.md` shows the ConfigMap.

- **Helm chart** lost: a templating language and chart versioning for one service; kustomize is
  built into `kubectl`.
- **Rollout replacing the Deployment in the base** lost: the base must stay a plain Deployment for
  clusters without Argo; `workloadRef` keeps it unchanged and matches the Gatekeeper escape hatch.

### D7. Canary component and NaN-safe analysis

The component mirrors oss-platform's `deployment/rollout-service` production shape
(`add-progressive-delivery` D4 and D10), so plain clusters and the platform run the same canary and
the same two analysis metrics.

`rollout.yaml`: `replicas: 4`, explicit `selector` (kustomize's label transformer does not know CRD
selectors), `workloadRef {apiVersion: apps/v1, kind: Deployment, name: fastapi-app-template,
scaleDown: never}`, steps `setWeight 25`, `pause {}`, `setWeight 50`, `pause 30s`, `setWeight 75`,
`pause 30s`, and background analysis `templates: [{templateName: success-rate}]`, `startingStep: 1`,
args `canary-hash` from `podTemplateHashValue: Latest` and `namespace` from `fieldRef
metadata.namespace`.

`kustomizeconfig.yaml`, listed under `configurations:` in the component, declares `nameReference`
for `spec/workloadRef/name` (kind Deployment, group `apps`) and
`spec/strategy/canary/analysis/templates/templateName` (kind AnalysisTemplate, group `argoproj.io`),
the two entries of Argo Rollouts' published kustomize transformer config
(`docs/features/kustomize/rollout-transform.yaml` at v1.10.2) this component needs. Verified on
2026-12-01 with kustomize v5.8.3: an overlay with `namePrefix: demo-` renames the Deployment and the
AnalysisTemplate and both Rollout references follow; without the file both references keep the old
names and the Rollout would fail with "workload not found" and "analysis template not found".

`analysistemplate.yaml` (namespaced; both metrics are the platform's ClusterAnalysisTemplate
metrics verbatim, with the Prometheus address as an extra argument). This file is the repository's
only copy of the canary queries; documents link to it.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: success-rate
spec:
  args:
    - name: namespace
    - name: canary-hash
    - name: requests-metric
      value: http_requests_total
    - name: error-filter
      value: 'status=~"5.."'
    - name: prometheus-address
      value: http://prometheus-operated.monitoring.svc.cluster.local:9090
  metrics:
    - name: canary-scraped
      initialDelay: 60s
      interval: 30s
      failureLimit: 1
      successCondition: result[0] >= 1
      provider:
        prometheus:
          address: "{{args.prometheus-address}}"
          query: |
            count(up{namespace="{{args.namespace}}",rollouts_pod_template_hash="{{args.canary-hash}}"} == 1) or vector(0)
    - name: success-rate
      initialDelay: 60s
      interval: 30s
      failureLimit: 1
      successCondition: result[0] >= 0.95
      provider:
        prometheus:
          address: "{{args.prometheus-address}}"
          query: |
            1 - (
              (sum(rate({{args.requests-metric}}{namespace="{{args.namespace}}",rollouts_pod_template_hash="{{args.canary-hash}}",{{args.error-filter}}}[1m])) or vector(0))
              /
              ((sum(rate({{args.requests-metric}}{namespace="{{args.namespace}}",rollouts_pod_template_hash="{{args.canary-hash}}"}[1m])) > 0) or vector(1))
            )
```

The default address is the Service the Prometheus Operator creates for any Prometheus in the
`monitoring` namespace (`prometheus-operated`), the common plain-cluster layout. On oss-platform the
address is `http://openchoreo-observability-prometheus.openchoreo-observability-plane.svc.cluster.local:9091`
(`add-observability` Context and D1, used by `add-progressive-delivery` D4); `docs/PLATFORM.md`
shows the override.

An idle canary scores `1 - 0/1 = 1`; with `FAULT_EVERY=2` and authenticated traffic it scores 0.5
and the second failed measurement aborts the Rollout, about two minutes after the canary starts.
Argo Rollouts resolves arguments across the whole metric and escapes quotes (`analysis/analysis.go`,
`ResolveMetricArgs`, v1.10.2), so the address is overridable per cluster and the error filter's
quotes survive.

The success-rate query alone fails open: with no series at all it scores 1, which is right for an
idle canary but would also hide a broken scrape (no PodMonitor selected, `METRICS_ENABLED=false`,
wrong port). The `canary-scraped` guard closes that edge exactly as the platform does: it counts the
canary's targets whose `up` is 1, fails at 0, and two failures abort the Rollout, so a canary that
cannot be measured is aborted, never promoted. Its `up` series carries
`rollouts_pod_template_hash` because the monitoring component copies that pod label.
`docs/PLATFORM.md` explains how to tell a scrape failure (`canary-scraped` failed) from a faulty
release (`success-rate` failed).

`just check-manifests` proves the arithmetic offline: it reads both queries from the rendered
AnalysisTemplate, substitutes the argument defaults plus `namespace=demo` and
`canary-hash=canary1`, writes a `promtool test rules` file and runs the Prometheus v3.15.1 image's
`promtool` (the platform's Prometheus version). Success-rate cases and expected values: no series
(1), flat counters (1), canary half 5xx (0.5), canary only 5xx (0), only the stable hash failing
(1). Guard cases: canary `up` 1 (1), canary `up` 0 (0), no `up` series for the canary hash (0).
Verified on 2026-12-01: the five success-rate cases pass with this query, and the naive form
without the `> 0) or vector(1)` denominator guard returns an empty result and NaN for the idle
cases. The three guard cases were added when the platform added its guard; task 1.2 ran all eight cases
on 2026-12-01 with the pinned digests and they pass, while the naive success-rate form returns
nothing for the idle and stable-only cases and NaN for flat counters, and a guard without
`or vector(0)` returns nothing for both unscraped cases. All four pinned digests still resolve.

A unit test also compares each of the template's two queries, whitespace collapsed, with
`tests/unit/platform_integration/fixtures/platform-canary-scraped.promql` and
`tests/unit/platform_integration/fixtures/platform-success-rate.promql`, verbatim copies of the
platform's queries taken from `add-progressive-delivery` D4 on 2026-12-01; task 1.3 re-checks the
copies against the merged platform file.

- **Referencing the platform's ClusterAnalysisTemplate** lost: clusters without oss-platform do not
  have it, and a kustomize component should be self-contained.
- **A separate error-ratio template with its own threshold** lost: two formulas for one decision
  would drift; the metric names and the query are now one contract.
- **The success-rate metric without the scrape guard** lost: it would pass every canary that
  Prometheus cannot see, and plain clusters would then behave differently from the platform.
- **A copy of the query in `docs/PLATFORM.md` or `docs/OBSERVABILITY.md`** lost for the same reason
  as the separate template: `rebuild-template`'s guide only says that the query belongs to the
  platform, task 6.3 points it at this file, and a docs test keeps every query out of `docs/`.

`podmonitor.yaml`: selector `app.kubernetes.io/name`, `podTargetLabels: [rollouts-pod-template-hash]`,
`podMetricsEndpoints: [{port: http, path: /metrics, interval: 15s, scrapeTimeout: 10s}]`.
PodMonitor rather than ServiceMonitor because it scrapes each pod directly and does not depend on
the Service's port names. A stock kube-prometheus-stack only selects PodMonitors labelled
`release: <its release name>`; `docs/PLATFORM.md` shows the kustomize `labels:` entry that adds it.

### D8. Rendering through a generated overlay

`scripts/platform_integration/render.py manifests` takes `sha=<sha>` (required),
`components=<csv>` and `repository=<image repo>`. It validates the SHA (`^[0-9a-f]{40}$`) and the
component names (directory listing of `deploy/kubernetes/components`), derives the image repository
as `ghcr.io/` + lower-case `github.com/project-slug` unless `repository=` is given (which must be a
lower-case image reference without tag or digest), and writes `build/render/kustomization.yaml`:

```yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources: [../../deploy/kubernetes/base]
components: [../../deploy/kubernetes/components/monitoring, ../../deploy/kubernetes/components/canary]
images: [{name: app-image, newName: ghcr.io/u-ways/fastapi-app-template, newTag: <sha>}]
commonAnnotations: {commit-sha: <sha>}
```

It then runs `{{runtime}} run --rm --network none --read-only --cap-drop ALL --security-opt
no-new-privileges -u <uid>:<gid> -v <repo>:/work:ro <kustomize_image> build /work/build/render`.
Verified on 2026-12-01: `commonAnnotations` reaches the Deployment, its pod template and the Rollout,
and the component patch sets `replicas: 0`.

- **`kubectl kustomize`** lost: the workstation has no `kubectl`. **A committed overlay edited with
  `kustomize edit`** lost: it leaves a dirty tree after every render.

### D9. Test layering and tool pins

| Layer | Runs in | Needs | Covers |
|---|---|---|---|
| `tests/unit/platform_integration/` | `just check` (`test-app`) | Python and `just` | descriptor schema and rules, port and name agreement, catalogue entity and CODEOWNERS format, `ownership`, `coverage_status`, recipe argument parsing (through `just` on invalid input), render overlay generation, raw manifest admission rules, probes, component shapes, analysis query texts (scrape guard and NaN-safe success rate) and their platform copies, canary signal, docs, bootstrap manifest entries (template only), CI job permissions and conditions |
| `just check-manifests` | CI `Validate` step after `just check`; locally on demand | container runtime, network for kubeconform | real kustomize renders (base; +monitoring; +monitoring,canary; a `namePrefix` overlay), kubeconform strict, `tests/manifests/` on rendered output, `promtool` test of the analysis query, `occ` render |

Two rules keep the unit tier green in generated repositories, where the bootstrap deletes
`.github/template/` and renames the app:

- assertions about `.github/template/bootstrap.json` or `.github/template/README.md.tmpl` (glob
  coverage, rendered README links) skip with a reason when the manifest is absent, as
  `test_repository_contract.py` does;
- no test or script hard-codes `fastapi-app-template`; expected names are read from
  `catalog-info.yaml`, so the bootstrap's leftover scan passes without listing `tests/` or
  `scripts/platform_integration/` in `replace_in`;
- no file this change adds names the template owner's handle: `docs/PLATFORM.md` and the ADRs
  name oss-platform without a `u-ways/oss-platform` link, because the template-bootstrap leftover
  scan allows the handle only in references to `u-ways/oss-security-workflows`, the README
  provenance line, the template's `LICENSE` line and the ADR header rows.

Tool pins live in one block at the top of the justfile; a unit test requires `name:tag@sha256:<64 hex>`
and commit-pinned schema URLs:

```just
# Tool images, pinned by tag and digest (verified 2026-12-01). Bump deliberately: occ must match
# the platform's OpenChoreo release.
kustomize_image   := "registry.k8s.io/kustomize/kustomize:v5.8.3@sha256:429eda4a1c76a7de458d0c4ca3ded9b5d764899ff6bdaeccc1d98b1b6ee873e4"
kubeconform_image := "ghcr.io/yannh/kubeconform:v0.8.0@sha256:faffaf43f95aa6425306e1ab8d6fcad72acb9049158f38e574c085ea1ec0f64e"
occ_image         := "ghcr.io/openchoreo/openchoreo-cli:v1.3.3@sha256:998b3c763ceeb982b1e4ce0773ea4a37bfb7ce69dc7a7eab022ce07c30aff9a1"
promtool_image    := "quay.io/prometheus/prometheus:v3.15.1@sha256:fa3302279710be2f21a8301ec17a8b4f2301fd829bd113839b3b6b02b6f191a2"
k8s_schema_version := "1.34.12"
k8s_schema_url  := "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/e62c03bd5a52fd34ff6ac28d083e2a300e0ae7c1/{{.NormalizedKubernetesVersion}}-standalone{{.StrictSuffix}}/{{.ResourceKind}}{{.KindSuffix}}.json"
crd_schema_url  := "https://raw.githubusercontent.com/datreeio/CRDs-catalog/b50f3fbc45169a14b6d2d3f767b32fd96ef4a3fa/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"
```

The recipes pass these values and the resolved `runtime` to the Python modules as environment
variables. Container runs are hardened: kustomize, occ and promtool with `--network none
--read-only --cap-drop ALL --security-opt no-new-privileges` (occ and promtool also `--tmpfs /tmp`,
which both need); kubeconform keeps network access for the schemas but is otherwise read-only and
unprivileged. Verified on 2026-12-01 for all four. Prometheus comes from `quay.io` (same digest as
the Docker Hub image, verified), which avoids Docker Hub's anonymous pull limits.

Verified on 2026-12-01: kubeconform v0.8.0 with these locations validates Deployment, Rollout,
AnalysisTemplate and PodMonitor in strict mode and rejects `spec.replica` with exit 1. 1.34.12 is the
newest schema set published; the manifests use only APIs that have been GA since 1.25. The bump
procedure is in `docs/PLATFORM.md`.

- **Running these checks inside `just check`** lost: `quality-gates` requires `just check` to work
  without containers or network.
- **Downloading binaries into `.cache/` with per-OS sha256 tables** lost: four tools times four
  platforms of checksums, while a container runtime is already required for the image.
- **A Dockerfile-format pin file for Dependabot** lost: `occ` must move in lockstep with the
  platform's OpenChoreo release and the schema URLs are commits, not images, so an automatic bump of
  one pin would break the contract more often than it helped.

### D10. Recipes and CI

All new recipes sit in `[group('platform')]`, each with a one-line comment. The ones that take
arguments are `[positional-arguments]` recipes with `*args` that forward `"$@"` to the Python
module. `common.py` parses the arguments: every argument must be `key=value` with a known key;
a bare word, a duplicate key or an unknown key exits 2 and lists the accepted keys. Verified on
2026-12-01 with just 1.56: `just set-owner team=payments owners="alice bob"` reaches the script as
`['team=payments', 'owners=alice bob']`, while a named parameter `sha=""` would receive the literal
`sha=abc`. `just --dry-run` prints `"$@"` unexpanded, so tests prove the forwarding by running the
recipes on invalid input, which fails in the parser before any container starts or file is written.
Those tests set `CONTAINER_RUNTIME` to a recording stub that fails the test if it is called, and
use the real `uv run --locked` in the already-synced environment (no network), which
`rebuild-template`'s quality-gates rule for stubs allows.

Every new recipe gets its row in the `docs/CONTRIBUTING.md` recipe table, and every new ADR its row
in the `docs/adr/README.md` index, in the same commit, because `rebuild-template`'s contract tests
fail otherwise.

| Recipe | Keys | Does |
|---|---|---|
| `render-workload *args` | `image` (default: the HEAD image) | `occ workload create` from `workload.yaml` to stdout |
| `render-manifests *args` | `sha` (required), `components`, `repository` | generated overlay, kustomize build to stdout |
| `check-manifests` | none | renders into `build/manifests/` (base; +monitoring; +monitoring,canary; `namePrefix: demo-`), kubeconform, `pytest tests/manifests`, `promtool test rules` on the generated query tests, `render-workload` into `build/manifests/workload.yaml` |
| `set-owner *args` | `team`, `owners` (both required) | ownership edit as in D3 |
| `report-coverage *args` | `sha` (default `git rev-parse HEAD`) | writes `build/reports/coverage-record.json` and prints `recorded=true` on stdout |
| `publish-coverage` | none (environment: `GH_TOKEN`, `GITHUB_REPOSITORY`, `EXPECTED_SHA`) | `python3 -I scripts/platform_integration/coverage_status.py publish` |

`CI.yml` changes:

- `Validate`, after `just check`: step `id: coverage-record` runs
  `just report-coverage "sha=$COVERAGE_SHA" >> "$GITHUB_OUTPUT"` with
  `env: COVERAGE_SHA: ${{ github.event.pull_request.head.sha || github.sha }}`, guarded by
  `if: ${{ !cancelled() && hashFiles('build/reports/coverage.json') != '' }}`. The recipe prints
  `recorded=true` as its only line on stdout (messages go to stderr), so the step stays one `just`
  invocation with an append, as `rebuild-template`'s CI contract test requires; the job exposes the
  value as output `coverage-record`. The existing `test-reports` upload follows with
  `if: ${{ !cancelled() }}`; then `just check-manifests`.
- New job `Coverage` (not a required check):

```yaml
  coverage:
    name: Coverage
    needs: [validate]
    if: >-
      ${{ !cancelled() && needs.validate.outputs.coverage-record == 'true' &&
          github.event_name != 'merge_group' &&
          (github.event_name != 'pull_request' ||
           github.event.pull_request.head.repo.full_name == github.repository) }}
    runs-on: ubuntu-26.04
    timeout-minutes: 5
    permissions: {contents: read, statuses: write}
    defaults: {run: {shell: bash}}
    steps:
      - uses: actions/checkout@<sha> # vX
        with: {persist-credentials: false}
      - uses: actions/download-artifact@<sha> # vX
        with: {name: test-reports, path: build/reports}
      - uses: ./.github/actions/setup-env
        with: {install-uv: "false"}   # just only: no uv, no Python, no uv sync
      - run: just publish-coverage
        env:
          GH_TOKEN: ${{ github.token }}
          EXPECTED_SHA: ${{ github.event.pull_request.head.sha || github.sha }}
          COVERAGE_STATUS_OPTIONAL: ${{ github.event_name == 'pull_request' }}
```

When `just check` fails before the tests (format, lint, types, OpenAPI), no record exists, the
output is unset and `Coverage` is skipped instead of failing on a missing artefact. A below-gate run
still has a record, so `!cancelled()` lets `Coverage` publish `failure`. No third-party Python package
is installed while `GH_TOKEN` with `statuses: write` is in the environment. The new `install-uv`
input of `setup-env` (default `"true"`) installs only `just` when `"false"`, so the just pin keeps
its single source. A unit test asserts that
`Coverage` is the only job with `statuses: write`, that its `if` contains the record condition and
excludes fork pull requests and merge groups, and that its `EXPECTED_SHA` is the expression
`Validate` records as `COVERAGE_SHA`.

### D11. Cross-repository contract

"Agreed" means the oss-platform design already uses the template's value. Task 1.3 re-read every
row against the change proposals merged on oss-platform `main` (`ba9f892`, 2026-12-01): every row not
marked otherwise is agreed, including both analysis queries, which equal the fixtures verbatim. Rows
marked **blocking** break the golden path or the capstone drill until resolved; each names an owner
and a fallback. "Mismatch" rows are platform-side differences that remain in the merged specs; the
template's values do not change. This build may not write to other repositories, so the issue text
for each mismatch (M1 to M3) is in the implementation pull request for the owner to file.

| Item | Template guarantees | Platform side | Status |
|---|---|---|---|
| Component type | the contract below holds for `deployment/rollout-service` only | `osp` default `OSP_COMPONENT_TYPE=deployment/rollout-service` (`add-osp-cli` D6, D10) | agreed |
| Port | 8080, container port `http`, descriptor endpoint `http` with no `targetPort` (so it equals `port`) | `deployment/rollout-service` takes the container, probe and scrape port from the Workload's single HTTP endpoint and requires `port == targetPort` (`add-progressive-delivery` D10, spec "Container port comes from the workload's HTTP endpoint"); its spike S4 fallback is a `port` parameter checked against the endpoint | agreed. Task 1.3: `add-osp-cli` D7 as merged sets `parameters.port` only for a type whose schema declares `port`, and `deployment/rollout-service` declares none, so the earlier mismatch is gone (under the S4 fallback, `osp`'s value 8080 is right) |
| Probes | liveness and startup `/health/liveness`, readiness `/health`; `/health` can take about 2 s with a slow dependency check (`rebuild-template` D8), so readiness needs a timeout of 3 s or more | `livenessPath` and `readinessPath` default to the same paths; the type sets no `timeoutSeconds`, so Kubernetes' 1 s applies | paths agreed. Mismatch for timing, confirmed by task 1.3 (`add-progressive-delivery` D10 as merged sets no probe timeout): harmless while `HEALTH_DEPENDENCY_URLS` is empty (the template default), but a service that sets it needs a 3 s readiness timeout; owner `add-progressive-delivery`; issue text in the implementation pull request (M1) |
| Shutdown | graceful shutdown within `SHUTDOWN_GRACE_SECONDS` (15 s), so the pod grace period must be above 15 s | the type sets no `terminationGracePeriodSeconds`, so Kubernetes' 30 s applies | agreed |
| Identity settings (**blocking**) | `OIDC_AUDIENCE` = app name in `workload.yaml`, which the descriptor checks enforce; no URL in `workload.yaml`; refuses to start without `OIDC_ISSUER` when `AUTH_ENABLED=true`; never uses discovery when `OIDC_JWKS_URL` is set | supplies exactly `OIDC_ISSUER` (equal to the tokens' `iss`) and `OIDC_JWKS_URL` (an address reachable from pods) per environment | interim owner `osp` (`add-osp-cli` D7 appends both, from `OSP_APP_OIDC_ISSUER` and `OSP_APP_OIDC_JWKS_URL`); long-term owner `add-openchoreo-core` or `add-progressive-delivery` (type `env` or a team-namespace ConfigMap through `envFrom`), open in `add-osp-cli`. A `*.localhost` issuer host may resolve to the pod's own loopback, so the JWKS URL must be proven from inside a pod (`add-osp-cli` spike 1.2, `add-capstone-demo` spike S11). Mismatch: `add-capstone-demo` D15's fallbacks write `OIDC_AUDIENCE` or `OIDC_JWKS_URL` into the demo repository's `workload.yaml`, which the descriptor checks reject (audience must equal the name; no URLs), so that repository's CI would go red. The template-compatible fallbacks are `OSP_APP_OIDC_JWKS_URL` for the JWKS URL and a release binding env override for `OIDC_AUDIENCE`; owner `add-capstone-demo`. Task 1.3 confirmed both the open owner and this mismatch in the merged specs; issue text in the implementation pull request (M2) |
| Delivery switches | `FAULT_EVERY="0"` (drill switch), `METRICS_ENABLED="true"` (canary prerequisite, never overridden to `false` where analysis runs) | drills override `FAULT_EVERY` per release through a production binding override (`add-capstone-demo` D10) | agreed |
| Drill traffic | with auth on, only requests with a valid bearer token for `OIDC_AUDIENCE` are eligible for `FAULT_EVERY`; anonymous calls get 401, are never faulted and score 1 | the capstone load loop (`add-capstone-demo` D10, D15) calls `GET /greetings/capstone` with a client-credentials token from ThunderID's `oss-platform-automation` client; its spike S11 proves the token's `aud` is accepted as the app name | agreed (fallbacks: see Identity settings). `progressive-delivery`'s own probe app has no auth and is unaffected |
| Metrics and analysis | names and labels of `service-runtime`; `/metrics` on `http`; canary component uses the platform's two metrics, `canary-scraped` and `success-rate` | cluster-wide PodMonitor with `podTargetLabels: [rollouts-pod-template-hash]`; ClusterAnalysisTemplate `success-rate` with the metrics `canary-scraped` and `success-rate`, `requests-metric=http_requests_total`, `error-filter=status=~"5.."` (`add-progressive-delivery` D4, D5) | agreed |
| Metrics exposure | `/metrics` is served without authentication on `http` (8080), the only endpoint, which has `external` visibility (found in review); `/docs` and `/openapi.json` are public on purpose; `docs/PLATFORM.md` and ADR 008 state that the external route must not forward `/metrics` | `deployment/rollout-service` reuses the upstream sample type's HTTPRoutes (`add-progressive-delivery` D1), which forward every path of an `external` endpoint; Prometheus scrapes pods directly and needs no route | mismatch: the external route must drop `/metrics` (a rule for that path without a working backend, or an allow-list); owner `add-progressive-delivery`; issue text in the implementation pull request (M3). Template follow-up: serve metrics on a separate container port that no route exposes and point the PodMonitor at it, which changes this contract, so it is tracked in this repository's issues |
| Prometheus address | component default `prometheus-operated.monitoring:9090`, overridable | `openchoreo-observability-prometheus.openchoreo-observability-plane.svc.cluster.local:9091` (`add-observability` Context and D1; `add-progressive-delivery` D4 uses the same) | agreed; `docs/PLATFORM.md` shows the override |
| Release identity | image `ghcr.io/<owner>/<repo>:<40-hex sha>`; `/health` `version` (from `.project-version`, the version source) and `metadata.buildSha` | `rollout-service` derives `commit-sha` from a tag of exactly 40 lower-case hex characters; the capstone counts responses by `/health` `metadata.buildSha` (`add-capstone-demo` D10, S7) and bumps `.project-version` | agreed; S7 answer given here |
| Coverage | status `coverage`, `coverage=NN.NN% minimum=MM%`; artefact `test-reports` with `coverage.json` and `coverage-record.json` (`schemaVersion` 1); figure = coverage.py `percent_covered` over statements and branches of `app`; key = full SHA = image tag | the capstone downloads `test-reports` with `gh run download`, reads `coverage.json` `totals.percent_covered` rounded down to one decimal, and keys it by the full SHA (`add-capstone-demo` D8); the policy minimum is 80 | agreed: both read the same measured figure; `coverage-record.json` and the token-free commit status are alternative read paths |
| Ownership | `catalog-info.yaml` `spec.owner: group:default/<team>`, `*` rule in `.github/CODEOWNERS`; `set-owner` follows `osp`'s edit rules | `osp` writes and validates them (`add-osp-cli` D11) | agreed |
| Team names | `set-owner` and the catalogue check use the team-tenancy rule and 1 to 10 owners | `add-team-tenancy` field rules; `platform` seeded | agreed |
| Workflow and bootstrap names | `.github/workflows/CI.yml` with job `Publish`; `.github/workflows/BOOTSTRAP.yml` | `osp` constants `IMAGE_WORKFLOW`, `PUBLISH_JOB`, `BOOTSTRAP_WORKFLOW` | agreed |
| Hardening | pod and container fields of D6 | golden-path type renders the same; Gatekeeper enforces | agreed |

## Risks / Trade-offs

- [Drill traffic without a token never triggers faults, so the capstone auto-abort cannot fail] →
  `add-capstone-demo` sends authenticated traffic (D11); the signal test proves both the
  authenticated 0.5 and the anonymous 1, and `docs/PLATFORM.md` names the token flow.
- [The golden-path type goes back to a `port` parameter (its spike S4 fallback)] → `osp` already
  sets it from the descriptor's `http` endpoint, 8080; the template's port does not change.
- [A platform fallback edits `workload.yaml` to change identity settings] → the descriptor checks
  turn the generated repository's CI red; D11 names the template-compatible overrides and task 1.3
  raises the mismatch.
- [No layer owns the identity settings long term] → `osp` supplies them for now; the descriptor
  already carries `OIDC_AUDIENCE`, so the platform's share is two variables.
- [A ThunderID issuer host does not resolve inside pods] → the service never calls discovery when
  `OIDC_JWKS_URL` is set; the docs say to set it to an in-cluster address.
- [Prometheus cannot scrape the canary (metrics off, PodMonitor not selected, wrong port)] → the
  `canary-scraped` guard aborts it instead of passing it, as on the platform; `docs/PLATFORM.md`
  explains how to tell that from a faulty release, and `METRICS_ENABLED` must stay `true`.
- [`rebuild-template` lands with different file names, keys or job names than assumed in Context] →
  spike 1.1 records the as-built values in this design before any other task; specs stay valid
  because they name behaviour, not paths, except where the paths are part of the contract.
- [A pinned image or schema commit disappears or moves] → tags plus digests and commit-pinned URLs;
  spike 1.2 re-verifies; fallback is the newest digest of the same tag.
- [`check-manifests` needs network for schemas and images, so it can flake in CI] → it runs once per
  `Validate`; kubeconform caches nothing between runs, so a retry of the job is the remedy; it is not
  part of `just check`.
- [GitHub's anonymous API limit (60 requests per hour) when the platform reads statuses] → one
  request per release; `osp` on the workstation can use the owner's token instead.
- [Two coverage numbers (template gate 85, platform policy 80)] → the status reports the measured
  value; each side applies its own minimum, documented in `docs/PLATFORM.md`.
- [The component's AnalysisTemplate drifts from the platform's `success-rate`] → both queries are
  copied verbatim, compared with fixture copies of the platform's queries and `promtool`-tested
  here; task 1.3 compares the fixtures with the merged platform file.
- [Users add `namePrefix` in their own overlays] → the component's `configurations:` file keeps the
  Rollout's references in step, and `check-manifests` renders a prefixed overlay.

## Migration Plan

Additive. Implement after `rebuild-template` is merged and archived. Merge it before oss-platform
`add-osp-cli` creates its smoke repository (`osp-smoke-api`, its task 1.4) or runs its live checks:
a repository takes the template's files at creation, and `osp`'s bootstrap wait needs
`catalog-info.yaml` to name the app, so a smoke repository created earlier would never pass that
wait. Generated repositories created before this change can copy `workload.yaml`,
`catalog-info.yaml` and `deploy/kubernetes/` by hand; `osp` falls back to one HTTP endpoint when
`workload.yaml` is missing. Rollback is reverting the squash commit; nothing outside the repository
changes, except commit statuses already posted.

## Open Questions

None for this repository. The Prometheus address question is closed: `add-observability` (Context,
D1) and `add-progressive-delivery` D4 both use the 9091 Service. The long-term owner of the identity
settings is tracked in D11 as a blocking platform item, and the platform-side mismatches there go
to their owners through task 1.3; the template's side of each is fixed by this design.

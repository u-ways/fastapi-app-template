# Spec Delta: platform-integration

## Purpose

Defines the contract between a generated service and the platform that hosts it: the OpenChoreo
workload descriptor, ownership records, release identity and coverage evidence, the canary analysis
signal and portable Kubernetes manifests that meet the platform's admission rules.

## ADDED Requirements

### Requirement: OpenChoreo workload descriptor

The repository SHALL contain `workload.yaml` at its root in the OpenChoreo workload descriptor
format, declaring exactly one endpoint named `http` of type `HTTP` on port 8080 with `external`
visibility, so the pinned OpenChoreo CLI turns it into a Workload resource for a prebuilt image.

#### Scenario: Descriptor converts to a Workload resource

- **WHEN** `just render-workload image=ghcr.io/u-ways/orders-api:<40-hex sha>` runs
- **THEN** it prints a Workload whose `spec.container.image` is that image reference and whose `spec.endpoints.http` has type `HTTP`, port 8080 and visibility `external`
- **AND** the command exits 0

#### Scenario: Unknown descriptor field is rejected

- **WHEN** `workload.yaml` gains a key the descriptor format does not define, such as a top-level `probes`
- **THEN** `just check` fails and names the file and the unknown key

### Requirement: Environment-independent descriptor configuration

The descriptor's `configurations.env` SHALL hold only values that are the same in every
environment. A literal value MUST NOT contain a URL scheme (match
`^[a-z][a-z0-9+.-]*://`) or be a dotted host name with a port (match
`^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+:[0-9]{1,5}$`), and variables whose names end in `_TOKEN`,
`_PASSWORD` or `_SECRET` MUST use `valueFrom.secretKeyRef` and MUST NOT have a literal `value`.

#### Scenario: URL in the descriptor

- **WHEN** a literal env value in `workload.yaml` is `https://idp.example.org` or `postgres://db:5432/app`
- **THEN** `just check` fails and names the variable and the URL rule

#### Scenario: Host and port in the descriptor

- **WHEN** a literal env value in `workload.yaml` is `db.internal:5432`
- **THEN** `just check` fails and names the variable and the host rule

#### Scenario: Secret given as a literal

- **WHEN** `DB_PASSWORD` is given a literal value in `workload.yaml`, alone or next to a `valueFrom`
- **THEN** `just check` fails and names the variable and asks for `secretKeyRef`

#### Scenario: Secret from another source

- **WHEN** `DB_PASSWORD` has a `valueFrom` that is empty or names only a `path`
- **THEN** `just check` fails and names the variable and asks for `secretKeyRef`

### Requirement: Each descriptor variable declared once

The descriptor's `configurations.env` SHALL declare each variable at most once, because the
converter keeps every entry and Kubernetes applies the last, which the descriptor checks would not
see.

#### Scenario: Variable declared twice

- **WHEN** `workload.yaml` declares `FAULT_EVERY` with `"0"` and again with `"2"`
- **THEN** `just check` fails with `workload.yaml: FAULT_EVERY is declared 2 times; declare each variable once`

### Requirement: Delivery switches declared in the descriptor

The descriptor SHALL declare `FAULT_EVERY` with value `"0"` and `METRICS_ENABLED` with value `"true"`
in `configurations.env`. `FAULT_EVERY` is the drill switch the platform MAY override per environment
or per release. `METRICS_ENABLED` is a prerequisite of canary analysis and MUST NOT be overridden to
`false` in any environment where canary analysis runs, because a canary without its metrics cannot
be measured: the analysis's scrape guard aborts it.

#### Scenario: Switches present in the rendered Workload

- **WHEN** `just render-workload image=<ref>` runs
- **THEN** the Workload's `spec.container.env` contains an entry with `key: FAULT_EVERY` and `value: "0"` and an entry with `key: METRICS_ENABLED` and `value: "true"`

#### Scenario: Metrics switch documented as fixed

- **WHEN** the documentation test reads the "Canary drills" section of `docs/PLATFORM.md`
- **THEN** it finds that `METRICS_ENABLED` must stay `true` wherever canary analysis runs, and `just check` fails if that statement is removed

### Requirement: Identity settings contract

The descriptor SHALL declare `OIDC_AUDIENCE` with a value equal to its `metadata.name`. The
platform SHALL need to supply only `OIDC_ISSUER` and `OIDC_JWKS_URL` per environment, and
`docs/PLATFORM.md` SHALL list exactly those two as the platform-supplied identity settings.

#### Scenario: Audience matches the app name

- **WHEN** `workload.yaml` sets `OIDC_AUDIENCE` to a value other than its `metadata.name`, or omits it
- **THEN** `just check` fails and names `OIDC_AUDIENCE` and the expected value

#### Scenario: Platform-supplied settings documented

- **WHEN** the documentation test reads the identity settings list in `docs/PLATFORM.md`
- **THEN** it contains exactly `OIDC_ISSUER` and `OIDC_JWKS_URL`

### Requirement: Single listening port

Every declaration of the service port SHALL agree on 8080: the `PORT` setting default, the image's
`EXPOSE` and `PORT`, the descriptor endpoint and the container port named `http` in the Kubernetes
manifests.

#### Scenario: Port drift is caught

- **WHEN** any one of those declarations is changed to a different port
- **THEN** `just check` fails and lists the declarations that disagree

### Requirement: Single application name

The justfile's `app_name`, `catalog-info.yaml` `metadata.name`, `workload.yaml` `metadata.name`, the
descriptor's `OIDC_AUDIENCE` and the names of the ServiceAccount, Deployment and Service in the
Kubernetes base SHALL all be the same app name.

#### Scenario: Name drift is caught

- **WHEN** `workload.yaml` `metadata.name` differs from `catalog-info.yaml` `metadata.name`
- **THEN** `just check` fails and lists every declaration with its value

### Requirement: Catalogue entity

The repository SHALL contain `catalog-info.yaml`, a Backstage `Component` entity named after the
repository, with `spec.type: service`, `spec.lifecycle` one of `experimental`, `production` or
`deprecated`, and the annotation `github.com/project-slug: <owner>/<repo>`. It SHALL NOT contain
`metadata.description`, which the bootstrap could not write safely as YAML.

#### Scenario: Catalogue entity is well formed

- **WHEN** `just check` validates `catalog-info.yaml`
- **THEN** `metadata.name` equals the app name, `spec.lifecycle` is an allowed value, `github.com/project-slug` equals `<owner>/<repo>` and there is no `metadata.description`

#### Scenario: Invalid lifecycle

- **WHEN** `spec.lifecycle` is `beta`
- **THEN** `just check` fails and names the field and the allowed values

### Requirement: Catalogue entity names the owning team

`catalog-info.yaml` SHALL set `spec.owner` to `group:default/<team>`, where `<team>` follows the
platform's team name rule: 2 to 24 characters of lowercase letters, digits and single hyphens,
starting with a letter and ending with a letter or digit.

#### Scenario: Valid owning team

- **WHEN** `just check` validates `catalog-info.yaml` with `spec.owner: group:default/platform`
- **THEN** the owner check passes

#### Scenario: Invalid owning team

- **WHEN** `spec.owner` is `group:default/Payments_Team`, `group:default/a`, `group:default/1team` or `group:default/pay--ments`
- **THEN** `just check` fails and names the field and the team name rule

### Requirement: Code owners

The repository SHALL contain `.github/CODEOWNERS` whose first rule is the default rule `*` listing
one or more owners, each a GitHub login (`@login`) or team (`@org/team`). Comments and further path
rules MAY follow; they belong to the owning team and tools MUST preserve them.

#### Scenario: Code owners file is valid

- **WHEN** `just check` validates `.github/CODEOWNERS`
- **THEN** the first rule is `*` followed by one or more entries, each a valid `@login` or `@org/team`

#### Scenario: Malformed owner

- **WHEN** the default rule reads `* alice` or `* @-alice`
- **THEN** `just check` fails and names the line and the malformed owner

### Requirement: Recipe arguments

Recipes that take arguments SHALL accept them as `key=value` words after the recipe name, forward
them unchanged to their script and reject a bare word, a duplicated key or an unknown key with exit
code 2 and a list of the accepted keys, before any container starts or file is written.

#### Scenario: Key-value arguments reach the script

- **WHEN** `just render-manifests sha=<40-hex sha> components=blue-green` runs
- **THEN** the script receives `sha` and `components` as separate values and fails only because `blue-green` is not a component

#### Scenario: Unknown key

- **WHEN** `just set-owner team=payments owners=alice colour=red` runs
- **THEN** it exits 2, names `colour`, lists `team` and `owners`, and changes no file

### Requirement: Ownership recipe

`just set-owner team=<team> owners="<owner> [<owner> ...]"` SHALL set `spec.owner` to
`group:default/<team>` and the owners of the `*` rule to the given GitHub logins or teams, change
nothing else in either file, and be idempotent.

#### Scenario: Ownership transfer

- **WHEN** `just set-owner team=payments owners="alice bob"` runs on a repository owned by `platform`
- **THEN** `catalog-info.yaml` has `spec.owner: group:default/payments`, the `*` rule reads `* @alice @bob`, and comments, other keys and other path rules are unchanged

#### Scenario: Re-running changes nothing

- **WHEN** the same `just set-owner` command runs a second time
- **THEN** `git diff --exit-code` reports no changes from the second run

### Requirement: Default code-owner rule maintenance

`just set-owner` SHALL de-duplicate owners case-insensitively, keeping the first spelling. When
CODEOWNERS has no `*` rule it SHALL insert one after the leading comments and blank lines. A `*` rule
that is not the first rule, or a second `*` rule, MUST be reported as an error and left unchanged.

#### Scenario: Duplicate owners

- **WHEN** `just set-owner team=payments owners="alice Alice bob"` runs
- **THEN** the `*` rule reads `* @alice @bob`

#### Scenario: Missing default rule

- **WHEN** CODEOWNERS holds a comment block and one rule `/docs/ @writers` and `just set-owner team=payments owners=alice` runs
- **THEN** `* @alice` is inserted after the comment block and before `/docs/ @writers`

#### Scenario: Misplaced default rule

- **WHEN** CODEOWNERS has `/docs/ @writers` as its first rule and `* @old` as its second
- **THEN** `just set-owner team=payments owners=alice` exits non-zero naming the misplaced `*` rule and neither file is modified

### Requirement: Ownership input validation

`just set-owner` MUST reject, before any file is written, a team that does not follow the platform's
team name rule, an owner that is not a valid GitHub login or `org/team`, and an owner list that has
fewer than 1 or more than 10 entries after de-duplication.

#### Scenario: Invalid input writes nothing

- **WHEN** `just set-owner` runs with `team=Payments_Team`, `team=a`, `team=pay--ments`, `owners="not a login!"` or eleven distinct owners
- **THEN** it exits non-zero naming the invalid value and the rule, and neither file is modified

### Requirement: Generated repositories carry their own identity

After the template bootstrap runs for a new repository, every platform-facing file SHALL name the new
repository: the descriptor name and `OIDC_AUDIENCE`, the catalogue entity name and project slug, and
the names and image repository in the Kubernetes manifests. No platform-facing file SHALL still
contain `fastapi-app-template`, every platform-facing YAML file SHALL still parse, and the unit tier
SHALL pass with the template-only assertions skipped.

#### Scenario: Bootstrap renames platform files

- **WHEN** the template bootstrap runs for `u-ways/orders-api` in a scratch copy
- **THEN** `workload.yaml`, `catalog-info.yaml` and every file under `deploy/kubernetes/` name `orders-api` where they named the template, and none contains `fastapi-app-template`

#### Scenario: Awkward description

- **WHEN** the bootstrap runs in a scratch copy with the description `Orders API: v2 #1 "beta" \ path`
- **THEN** `workload.yaml`, `catalog-info.yaml` and the files under `deploy/kubernetes/` parse as YAML and `catalog-info.yaml` `metadata.name` is `orders-api`

#### Scenario: Unit tier after bootstrap

- **WHEN** `just check` runs in the bootstrapped copy, where `.github/template/` no longer exists
- **THEN** it passes and the assertions that need the bootstrap manifest are reported as skipped, not failed

### Requirement: Commit SHA annotation

Rendered manifests SHALL carry the annotation `commit-sha` whose value is the full 40-character
lowercase SHA of the commit the image was built from, on every workload's metadata and pod template,
and the image tag SHALL be that same SHA.

#### Scenario: Annotation matches the image

- **WHEN** `just render-manifests sha=<40-hex sha>` runs
- **THEN** the Deployment's image is `ghcr.io/<owner>/<repo>:<sha>` and both the Deployment and its pod template carry `commit-sha: <sha>`

#### Scenario: Short SHA refused

- **WHEN** `just render-manifests sha=8b514a1cb354` runs
- **THEN** it exits non-zero with a message that a full 40-character SHA is required

### Requirement: Coverage record

After the unit tier has run, `just report-coverage` SHALL write `build/reports/coverage-record.json`
with `schemaVersion` 1, `repository`, `commit` (the full SHA), `coverage` (coverage.py's total
percentage over statements and branches of the `app` package, rounded to two decimals), `minimum`
(the project's coverage gate) and `generatedAt` (UTC, RFC 3339). The coverage gate SHALL use the same
two-decimal precision, so `just check` and the record never disagree.

#### Scenario: Record written from the coverage report

- **WHEN** the unit tier's coverage report shows 87.4219% and the gate is 85
- **THEN** the record contains `"coverage": 87.42` and `"minimum": 85`, and `commit` equals `git rev-parse HEAD`

#### Scenario: Rounding agrees with the gate

- **WHEN** the coverage report shows 84.996% against a gate of 85, and in another run 84.6%
- **THEN** the first record has `"coverage": 85.0` and state `success` and `just check` passes; the second has `84.6` and state `failure` and `just check` fails

#### Scenario: No coverage data

- **WHEN** `just report-coverage` runs before any test run produced a coverage report
- **THEN** it exits non-zero with a message telling the user to run `just test-app` first and writes no record

### Requirement: Coverage published per commit

CI SHALL publish the coverage record as a GitHub commit status with context `coverage` on the record's
commit (the pushed commit, or a pull request's head commit), state `success` when the rounded
coverage meets the minimum and `failure` otherwise, and description `coverage=<NN.NN>% minimum=<MM>%`,
and SHALL keep the record in the `test-reports` artefact as `coverage-record.json`. Only the publishing
job SHALL hold `statuses: write`, and it SHALL install no third-party Python package.

#### Scenario: Main-branch build publishes coverage

- **WHEN** a push to `main` at commit `<sha>` finishes the unit tier with 87.42% coverage and a gate of 85
- **THEN** commit `<sha>` has a `coverage` status in state `success` with description `coverage=87.42% minimum=85%` linking to the workflow run, and the run's `test-reports` artefact holds `coverage-record.json` for `<sha>`

#### Scenario: Coverage below the minimum

- **WHEN** a run measures 72.10% against a gate of 85
- **THEN** the `coverage` status on that commit is `failure` with description `coverage=72.10% minimum=85%`

#### Scenario: Checks fail before the tests

- **WHEN** `just check` fails on linting, so no coverage report exists
- **THEN** no record is written, the `Coverage` job is skipped, and no job fails because of a missing artefact

#### Scenario: Pull request from a fork

- **WHEN** CI runs for a pull request whose head repository differs from the base repository
- **THEN** no status is published and the workflow does not fail for that reason

### Requirement: Coverage status bound to the tested commit

The record is written by a job that runs the tests and their dependencies, so the publishing job
SHALL take only the coverage figure from it: it SHALL publish on the commit and repository its own
run tested, read the minimum from the checked-out `pyproject.toml`, and refuse a record that names
another commit or repository or whose figures are not finite numbers from 0 to 100.

#### Scenario: Record names another commit

- **WHEN** the `coverage-record.json` that reaches the publishing job names a commit or repository other than the one the run tested, or holds `Infinity`
- **THEN** no status is published and the publishing job fails, naming the mismatch

#### Scenario: Lowered minimum in the record

- **WHEN** the record says `"minimum": 0` with coverage 72.10 while `pyproject.toml` has `fail_under = 85`
- **THEN** the published status is `failure` with description `coverage=72.10% minimum=85%`

### Requirement: Manifests meet the platform admission rules

Every pod template in the Kubernetes manifests SHALL set `runAsNonRoot: true`, `runAsUser` and
`runAsGroup` 65534, `seccompProfile.type: RuntimeDefault` and `automountServiceAccountToken: false`,
and every container SHALL set `allowPrivilegeEscalation: false`, `privileged: false`,
`readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]` and CPU and memory requests and limits.

#### Scenario: Missing hardening field

- **WHEN** a manifest change removes `allowPrivilegeEscalation: false` from the container
- **THEN** `just check` fails and names the file, the resource, the container and the missing field

### Requirement: Health probe contract

The Kubernetes manifests SHALL probe liveness on `GET /health/liveness`, readiness on `GET /health`
and start-up on `GET /health/liveness`, all on the container port named `http`.

#### Scenario: Probes in the base

- **WHEN** the base Deployment is inspected by `just check`
- **THEN** its container declares liveness, readiness and startup HTTP probes with those paths and port `http`

### Requirement: Canary analysis signal

The request metrics of the `service-runtime` capability SHALL yield the success rate the platform's
canary analysis computes: 1 minus the sum of `http_requests_total` samples with a 5xx `status`
divided by the sum of all `http_requests_total` samples, from one scrape of one process.

#### Scenario: Faulty release with authenticated traffic

- **WHEN** the service runs with authentication enabled and `FAULT_EVERY=2`, receives 20 requests to the demo resource each with a valid bearer token for `OIDC_AUDIENCE`, plus probe and scrape traffic, and `/metrics` is scraped
- **THEN** the computed success rate is exactly 0.5

#### Scenario: Faulty release with authentication disabled

- **WHEN** the same traffic is sent without tokens to a service running with `AUTH_ENABLED=false` and `FAULT_EVERY=2`
- **THEN** the computed success rate is exactly 0.5

#### Scenario: Healthy release

- **WHEN** the authenticated traffic is sent with `FAULT_EVERY=0`
- **THEN** the computed success rate is exactly 1

### Requirement: Canary drills need authenticated traffic

With authentication enabled, only requests carrying a valid bearer token for `OIDC_AUDIENCE` SHALL
count towards fault injection, so drill traffic MUST call a protected route such as
`GET /greetings/{name}` with such a token. `docs/PLATFORM.md` SHALL state this, name the token flow
(client credentials from the platform's identity provider, with the app name as audience) and warn
that anonymous drill traffic receives 401 responses and scores 1.

#### Scenario: Anonymous drill traffic is never faulted

- **WHEN** the service runs with authentication enabled and `FAULT_EVERY=2` and receives 20 requests to the demo resource without a token
- **THEN** every response is 401, no response is 500, and the computed success rate is exactly 1

#### Scenario: Drill guidance documented

- **WHEN** the documentation test reads the "Canary drills" section of `docs/PLATFORM.md`
- **THEN** it finds the bearer token requirement and the anonymous-traffic warning

### Requirement: Kustomize base

`deploy/kubernetes/base` SHALL render, with `kustomize build`, one ServiceAccount, one Deployment and
one ClusterIP Service for the service, with no namespace set, no OpenChoreo or Argo resources, and the
container image given by the logical name `app-image`.

#### Scenario: Base renders

- **WHEN** `kustomize build deploy/kubernetes/base` runs with the pinned kustomize
- **THEN** it outputs exactly one ServiceAccount, one Deployment and one Service, none with `metadata.namespace`

### Requirement: Release rendering

`just render-manifests sha=<sha> [components=<list>] [repository=<image repository>]` SHALL render the
base plus the named kustomize components, with the image `<repository>:<sha>` in place of `app-image`
(default repository `ghcr.io/` plus the lower-cased `<owner>/<repo>`) and the `commit-sha` annotation
applied, and write the result to standard output.

#### Scenario: Rendered with components

- **WHEN** `just render-manifests sha=<sha> components=monitoring,canary` runs
- **THEN** the output contains the base resources, the PodMonitor, the Rollout and the AnalysisTemplate, and every workload carries `commit-sha: <sha>`

#### Scenario: Image repository override

- **WHEN** `just render-manifests sha=<sha> repository=registry.example.org/team/orders-api` runs
- **THEN** the Deployment's image is `registry.example.org/team/orders-api:<sha>`

#### Scenario: Unknown component

- **WHEN** `just render-manifests sha=<sha> components=blue-green` runs
- **THEN** it exits non-zero and lists the available components

### Requirement: Monitoring component

`deploy/kubernetes/components/monitoring` SHALL add a PodMonitor that scrapes the container port
named `http` at `/metrics` every 15 seconds and copies the pod label `rollouts-pod-template-hash` onto
every scraped series.

#### Scenario: PodMonitor rendered

- **WHEN** `just render-manifests sha=<sha> components=monitoring` runs
- **THEN** the output includes a `monitoring.coreos.com/v1` PodMonitor selecting the service's pods with `podTargetLabels: [rollouts-pod-template-hash]`, port `http`, path `/metrics` and interval `15s`

### Requirement: Canary component

`deploy/kubernetes/components/canary` SHALL scale the Deployment to 0 replicas and add an Argo Rollout
that references it with `workloadRef`, uses canary steps 25%, an indefinite pause, 50% and 75%, and
runs background analysis from a namespaced AnalysisTemplate `success-rate` from the second step
onwards. It SHALL ship a kustomize configuration that keeps the Rollout's `workloadRef.name` and
analysis `templateName` pointing at the renamed objects when an overlay adds a name prefix or suffix.

#### Scenario: Canary rendered

- **WHEN** `just render-manifests sha=<sha> components=monitoring,canary` runs
- **THEN** the Deployment has `replicas: 0`, a Rollout references it through `workloadRef` with `spec.strategy.canary` and the analysis template `success-rate`, and the Rollout carries `commit-sha: <sha>`

#### Scenario: Renamed overlay keeps references

- **WHEN** `just check-manifests` renders an overlay of the base and both components with `namePrefix: demo-`
- **THEN** the Rollout's `workloadRef.name` equals the renamed Deployment's name and its `templateName` equals the renamed AnalysisTemplate's name

### Requirement: NaN-safe success-rate analysis

The AnalysisTemplate `success-rate` SHALL compute 1 minus the canary's 5xx share of
`http_requests_total`, counting only series with the canary's `rollouts_pod_template_hash` in the
Rollout's namespace, evaluate to 1 when the canary has no traffic or no series, and succeed at 0.95
or above.

#### Scenario: Idle canary passes

- **WHEN** `just check-manifests` evaluates the template's query with the pinned `promtool` for a canary with no series, and for one whose counters do not move
- **THEN** both evaluations return exactly 1, never an empty result or NaN, which meets the success condition

#### Scenario: Faulty canary fails

- **WHEN** the same evaluation uses series in which half of the canary's requests have `status="500"`
- **THEN** the result is 0.5, which fails the success condition

#### Scenario: Stable errors ignored

- **WHEN** only the stable hash's series have `status="500"`
- **THEN** the result for the canary hash is 1

### Requirement: Unscraped canary fails the analysis

The AnalysisTemplate `success-rate` SHALL also run a `canary-scraped` metric, with the same delay,
interval and failure limit as the success rate, that counts the canary's `up` series of value 1 in
the Rollout's namespace and succeeds only at 1 or more, so that a canary Prometheus cannot scrape is
aborted instead of passing.

#### Scenario: Unscraped canary

- **WHEN** `just check-manifests` evaluates the guard query with the pinned `promtool` for a canary hash with no `up` series, and for one whose `up` is 0
- **THEN** both evaluations return 0, which fails the success condition

#### Scenario: Scraped canary

- **WHEN** the same evaluation uses a canary hash whose `up` is 1
- **THEN** the result is 1, which meets the success condition

### Requirement: Canary query matches the platform

The AnalysisTemplate's `canary-scraped` and `success-rate` queries SHALL each equal, with whitespace
collapsed, the platform's query of the same metric as recorded verbatim in
`tests/unit/platform_integration/fixtures/platform-canary-scraped.promql` and
`tests/unit/platform_integration/fixtures/platform-success-rate.promql`.

#### Scenario: Query drifts from the platform's

- **WHEN** either of the template's queries differs from the recorded platform query in anything but whitespace
- **THEN** `just check` fails and shows both queries

### Requirement: Single copy of the canary query

The AnalysisTemplate SHALL be the repository's only copy of the canary analysis queries; documents
SHALL link to `deploy/kubernetes/components/canary/analysistemplate.yaml` instead of repeating them.

#### Scenario: Query copied into documentation

- **WHEN** a Markdown file under `docs/` contains a code block that uses `rollouts_pod_template_hash`
- **THEN** `just check` fails, names the file and asks for a link to the AnalysisTemplate instead

### Requirement: Rendered manifests are validated

`just check-manifests` SHALL render the base, base plus `monitoring`, base plus `monitoring` and
`canary`, and a name-prefixed overlay of all three, validate each with kubeconform in strict mode
against pinned schemas, re-apply the admission rule checks to the rendered output, unit-test both
analysis queries with `promtool` and render the OpenChoreo Workload. CI SHALL run it on every pull
request and push.

#### Scenario: Invalid field in a component

- **WHEN** a manifest contains a field the pinned schema does not define, such as `spec.replica`
- **THEN** `just check-manifests` fails and names the resource and the field

### Requirement: Hardened tool containers

Every tool container the platform recipes start SHALL run as the calling user with a read-only root
filesystem, all capabilities dropped and no privilege escalation. The kustomize, OpenChoreo CLI and
`promtool` containers SHALL also run without network access.

#### Scenario: Container arguments

- **WHEN** the unit tests build the container command for each tool
- **THEN** every command has `--read-only`, `--cap-drop ALL` and `--security-opt no-new-privileges`, and the kustomize, occ and promtool commands also have `--network none`

### Requirement: Platform contract documented

`docs/PLATFORM.md` SHALL describe the contract: port, probe paths, the environment variables the
platform supplies or may override, metric names and labels, the fault switch and drill traffic, the
coverage status and artefact and which statuses a reader may trust, the ownership files, which
ownership record is authoritative, that `/metrics` is anonymous on the external endpoint, and the
recipes. Every `just` recipe it names, inline or as a command in a fenced code block, SHALL exist.

#### Scenario: Documentation names a missing recipe

- **WHEN** `docs/PLATFORM.md` mentions `just render-manifests` but the recipe is renamed
- **THEN** `just check` fails and names the missing recipe

#### Scenario: Missing recipe in a code block

- **WHEN** a fenced code block in `docs/PLATFORM.md` runs `just validate-manifests`, which the justfile lacks
- **THEN** `just check` fails and names the missing recipe

### Requirement: Plain-cluster prerequisites documented

The "Plain Kubernetes" section of `docs/PLATFORM.md` SHALL cover the Argo Rollouts and Prometheus
Operator CRDs, the PodMonitor selector label a stock kube-prometheus-stack needs, the Prometheus
address override, the capacity gap when the canary component is first enabled, and GHCR package
visibility.

#### Scenario: Prerequisites present

- **WHEN** the documentation test reads the "Plain Kubernetes" section
- **THEN** it finds `rollouts.argoproj.io`, `podmonitors.monitoring.coreos.com`, the `release` label, `prometheus-address` and `imagePullSecrets`

### Requirement: Contract linked from both READMEs

The template's `README.md` and the generated-project README template SHALL link `docs/PLATFORM.md`.

#### Scenario: Generated README links the contract

- **WHEN** the bootstrap renders `README.md` from the generated-project template
- **THEN** the rendered README links `docs/PLATFORM.md`

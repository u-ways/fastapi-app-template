# Spec Delta: template-bootstrap

## Purpose

Defines how a repository created from the template becomes a correctly named project that passes all
its checks, without manual edits, and how the template keeps proving that this works.

## ADDED Requirements

### Requirement: The template is a working project
The template repository SHALL use its own real identity (`fastapi-app-template`, owner `u-ways`)
everywhere, with no unrendered placeholder tokens. `just check`, `just build-image` and
`just test-image` SHALL pass on a fresh clone.

#### Scenario: Fresh clone
- **WHEN** a contributor clones the template and runs `just setup`, `just check` and `just build-image test-image`
- **THEN** all three succeed

### Requirement: Bootstrap inputs are validated
The bootstrap SHALL take a repository name, an owner and an optional description. It SHALL derive an
app name: the repository name lower-cased, with `_` and `.` replaced by `-`. That name SHALL be a
DNS-1123 label of at most 63 characters. An empty description SHALL become `<app name> service`.
With an invalid owner, app name or description it SHALL exit non-zero, explain why and change no
file.

#### Scenario: Name needing normalisation
- **WHEN** the bootstrap runs with repository name `Billing_API` and owner `example-org`
- **THEN** the app name is `billing-api` and the repository slug stays `example-org/Billing_API` in URLs

#### Scenario: Invalid input
- **WHEN** the bootstrap runs with a description containing a newline
- **THEN** it exits non-zero with a message about the description and `git status` shows no changes

#### Scenario: Empty description
- **WHEN** the bootstrap runs for `example-org/billing-api` with an empty description
- **THEN** the project description becomes `billing-api service` and the template's description appears nowhere

### Requirement: Template identity is replaced precisely
The bootstrap SHALL replace, in this order, the template's Pages URL with the generated repository's
Pages URL, the template's image path with `ghcr.io/<owner>/<repo>` lower-cased,
`u-ways/fastapi-app-template` with `<owner>/<repo>`, and `fastapi-app-template` with the app name. It
SHALL do so only in the files that the bootstrap manifest lists.

#### Scenario: Shared workflow reference preserved
- **WHEN** the bootstrap runs for owner `example-org`
- **THEN** `.github/workflows/CI.yml` still references `u-ways/oss-security-workflows` unchanged

#### Scenario: Pages and image URLs rewritten
- **WHEN** the bootstrap runs for `Example-Org/Billing_API`
- **THEN** documentation links point at `https://example-org.github.io/Billing_API/` and `ghcr.io/example-org/billing_api`, and no link names the template's Pages site or image

### Requirement: Project metadata is reset for the new owner
The bootstrap SHALL set the project description, escaped for each file type (TOML, JSON, YAML or
Markdown), point CODEOWNERS at `@<code-owner>` and reset `.project-version` to `0.1.0`. It SHALL add
a copyright line for the current year and the owner to `LICENSE` and keep the template's own
copyright line, as the MIT licence requires. `<code-owner>` defaults to the owner. It SHALL be the
creating user when the owner is an organisation.

#### Scenario: Version reset
- **WHEN** the bootstrap completes
- **THEN** `.project-version` contains `0.1.0` and `/health` reports version `DEV-SNAPSHOT` on a local run

#### Scenario: Organisation-owned repository
- **WHEN** the user `alice` creates `example-org/billing-api` from the template
- **THEN** `.github/CODEOWNERS` assigns `*` to `@alice`, and `LICENSE` names `example-org` and still contains the template's copyright line

#### Scenario: Description with special characters
- **WHEN** the bootstrap runs with the description ``Billing: invoices # and `credits` {{ "quoted" }}``
- **THEN** every YAML and TOML file still parses, `just --list` still works, and the project description reads back exactly as given

### Requirement: Generated README and template-only files
The bootstrap SHALL replace `README.md` with the generated-project README rendered from the template
copy in `.github/template/`. It SHALL then delete:
- `.github/template/`;
- the `BOOTSTRAP`, `TEMPLATE` and `ONBOARDING` workflows;
- the template-only ruleset;
- the bootstrap script and its tests;
- the ADRs that only concern the template (the first-run bootstrap and the fresh history);
- `openspec/`.

#### Scenario: Template-only files removed
- **WHEN** the bootstrap completes
- **THEN** none of the files above exist, and `docs/TEMPLATE.md` remains as the customisation checklist

### Requirement: No template name left behind
After a bootstrap, the only remaining occurrence of the string `fastapi-app-template` in tracked files,
apart from occurrences inside the new project's own names, SHALL be the provenance line in the
generated README, and the bootstrap SHALL check this itself: on the planned result before it changes
any file, and again after the post-steps. If any other occurrence remains, it SHALL fail and list
each file and line.

#### Scenario: Leftover detection
- **WHEN** a new file containing `fastapi-app-template` is added outside the manifest and the bootstrap runs
- **THEN** the bootstrap exits non-zero, names that file and line, and has changed no file

#### Scenario: Name that contains the template name
- **WHEN** the bootstrap runs with `name=fastapi-app-template-demo`
- **THEN** it exits 0, and the project name, repository URL and Pages URL each read `fastapi-app-template-demo` exactly

### Requirement: Template owner handle left only where allowed
After a bootstrap, the template owner's handle `u-ways` SHALL remain only in references to
`u-ways/oss-security-workflows`, the README provenance line, the template's copyright line in
`LICENSE` and the `Owner` and `Deciders` rows of inherited ADRs, unless it is part of the new
project's own owner, code owner or repository. The bootstrap SHALL check this itself and fail with
each file and line otherwise.

#### Scenario: Owner handle left behind
- **WHEN** a file in the manifest mentions `@u-ways` outside the allow-listed places and the bootstrap runs with another owner, including `u-ways-e`
- **THEN** the bootstrap exits non-zero and names that file and line

#### Scenario: Repository of the template owner
- **WHEN** the bootstrap runs with `owner=u-ways`
- **THEN** it exits 0, with `* @u-ways` in `CODEOWNERS` and no second copyright line for the same owner

### Requirement: Bootstrap is safe to re-run and preview
Running the bootstrap on an already bootstrapped tree SHALL exit 0, print that there is nothing to do
and change no file. A `--dry-run` flag SHALL print every planned edit and deletion without writing
anything.

#### Scenario: Second run
- **WHEN** the bootstrap runs twice on the same tree
- **THEN** the second run exits 0 and `git status` is the same as after the first

#### Scenario: Preview
- **WHEN** the bootstrap runs with `--dry-run`
- **THEN** it lists the planned changes and `git status` shows no changes

### Requirement: First-run workflow in generated repositories
The `BOOTSTRAP` workflow SHALL run on the first push to `main` of a repository generated from the
template, using the repository's name, owner and description. It SHALL commit the result to `main`
as one verified commit, `chore: bootstrap from fastapi-app-template`, made through the GitHub API, and
then dispatch `CI` on `main`. It SHALL do nothing in the template repository or in forks.

#### Scenario: Generated repository
- **WHEN** a user creates `example-org/billing-api` from the template
- **THEN** `main` gains one verified bootstrap commit, the `BOOTSTRAP` workflow file no longer exists, and a `CI` run for that commit completes green

#### Scenario: Template repository
- **WHEN** a commit lands on `main` of `u-ways/fastapi-app-template`
- **THEN** the `BOOTSTRAP` job is skipped

#### Scenario: Fork
- **WHEN** someone forks the template and pushes to the fork's `main`
- **THEN** the `BOOTSTRAP` job is skipped

#### Scenario: Concurrent push
- **WHEN** a new commit reaches `main` while the bootstrap is running
- **THEN** the bootstrap commit is rejected because the head moved, the workflow fails with a message, and `main` is not overwritten

### Requirement: Bootstrap runs with the CI toolchain
The `BOOTSTRAP` workflow SHALL check out the repository and set up the same uv and Python toolchain
as CI before it runs the bootstrap, because the post-steps re-export the OpenAPI document and check
the lockfile. The post-steps SHALL be mandatory.

#### Scenario: Toolchain missing
- **WHEN** the bootstrap script runs its post-steps and `uv` is not on `PATH`
- **THEN** it exits non-zero with a message that uv is required, before committing anything

### Requirement: Nothing is published before bootstrap
In a generated repository, CI runs for commits made before the bootstrap commit SHALL NOT push images
or deploy docs.

#### Scenario: Initial commit
- **WHEN** CI runs for the initial commit of a newly generated repository
- **THEN** `Publish` and `Docs` are skipped and no package is created under the new repository's name

### Requirement: Local bootstrap entry point
`just bootstrap-template name=<repo> owner=<owner> description=<text> code-owner=<login>` SHALL run
the same bootstrap on the local working tree, so that a person or a tool can bootstrap a clone
before pushing. It SHALL exit non-zero on any validation or post-condition failure.

#### Scenario: Local bootstrap then check
- **WHEN** `just bootstrap-template name=billing-api owner=example-org description="Billing API"` runs on a fresh clone
- **THEN** the tree is bootstrapped and `just check` passes on it

### Requirement: The template continuously proves the bootstrap
In the template repository only, a `Template Bootstrap` check SHALL run on every pull request and on
every push to `main`. It SHALL bootstrap a temporary copy with sample inputs, then run `just check`
and `just build-image test-image` on that copy. A dedicated `Managed: Template Checks` ruleset SHALL
require this check.

#### Scenario: Change that breaks generated repositories
- **WHEN** a pull request adds a hard-coded `fastapi-app-template` reference that the manifest does not cover
- **THEN** the `Template Bootstrap` check fails and the pull request cannot be merged

### Requirement: Template README sections
The template README SHALL contain these sections: Overview; How to create a new service from this
template; Project customisation checklist (short bullets and a link to `docs/TEMPLATE.md`); Quick
start; API documentation (the published Pages URL and the live `/docs`); Project structure; Testing
approach; Documentation; Releasing; Contributing; Licence.

#### Scenario: Documented commands work
- **WHEN** a reader follows the README's quick start on a machine with uv, git and docker
- **THEN** every listed command succeeds as written

#### Scenario: Sections checked
- **WHEN** the contract tests read `README.md` in the template repository
- **THEN** every section above is present, in that order

### Requirement: Documentation set
The `docs/` folder SHALL hold `TEMPLATE.md`, `CONTRIBUTING.md`, `RELEASING.md`, `CONFIGURATION.md`,
`AUTHENTICATION.md`, `OBSERVABILITY.md`, `OPENAPI.md`, `IMAGE.md` and ADRs under `docs/adr/`.

#### Scenario: Missing document
- **WHEN** `docs/IMAGE.md` is deleted and the contract tests run
- **THEN** the contract tests fail and name the missing file

#### Scenario: Configuration reference complete
- **WHEN** the contract tests compare the settings model with `docs/CONFIGURATION.md`
- **THEN** every environment variable the service reads is documented with its default or marked as required

### Requirement: Generated README structure
The README that the bootstrap renders SHALL have, in order: a title equal to the repository name; a
CI badge for `<owner>/<repo>`; an Overview that contains the project description; a Quick start
code block whose commands each carry a trailing comment; a Project structure section; a
Documentation table that links every file in `docs/`; and a closing provenance line naming the
template and its version.

#### Scenario: Rendered README checked
- **WHEN** the template is bootstrapped as `example-org/sample-service` with the description `Sample service`
- **THEN** the README's title is `sample-service`, its badge points at `example-org/sample-service`, its Overview contains `Sample service`, every Quick start command has a trailing comment, and its Documentation table links every file in `docs/`

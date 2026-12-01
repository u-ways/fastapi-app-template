# Template and customisation

- [What the bootstrap does](#what-the-bootstrap-does)
- [Customisation checklist](#customisation-checklist)
- [Repository settings](#repository-settings)
- [Private repositories](#private-repositories)
- [Removing the greetings demo](#removing-the-greetings-demo)

<!-- >>> template-only -->
> [!NOTE]
> You are reading this in the template itself. Create a service with **Use this template** or
> `gh repo create <owner>/<name> --template u-ways/fastapi-app-template --public`; the `Bootstrap`
> workflow then runs on the new repository's first push. To try it locally on a clone instead, run
> `just bootstrap-template name=<name> owner=<owner> description="<one line>"` before the first push.
<!-- <<< template-only -->

## What the bootstrap does

On the first push to a repository created from the template, the `Bootstrap` workflow runs
`scripts/bootstrap.py` with the repository's name, owner and description, and commits the result as
one verified commit, `chore: bootstrap from <template>`. It then starts `CI` on that commit. The
bootstrap:

- replaces the template's Pages URL, image path, repository slug, name and description in the files
  its manifest lists, escaping the description for each file type;
- derives the app name from the repository name (lower case, `_` and `.` become `-`);
- points `.github/CODEOWNERS` at the owner, or at the creating user when the owner is an
  organisation;
- adds your copyright line to `LICENSE` and keeps the template's, as the MIT licence requires;
- resets `.project-version` to `0.1.0` and renders this repository's `README.md`;
- deletes the template-only files: the bootstrap itself, its manifest, the `Bootstrap`, `Template` and
  `Onboarding` workflows, the template checks ruleset, two template ADRs and `openspec/`;
- re-exports `docs/api/openapi.json`, checks the lockfile, and fails if the template's name or owner
  is left anywhere it should not be.

Until the bootstrap commit lands, CI publishes nothing.

## Customisation checklist

- [ ] Run `just setup` and `just check` on a clone.
- [ ] Run `just configure-repository` once, as a repository admin (see below).
- [ ] Rename or remove the greetings demo (see below) and add your own routes and tests.
- [ ] Set `OIDC_ISSUER` and `OIDC_AUDIENCE` for your identity provider where you deploy.
- [ ] Review `.github/rulesets/` and the required checks.
- [ ] Review the time-boxed `licences-exclusions` of the `Security` job in `.github/workflows/CI.yml`
      before their dates; `Security / Result` fails once one expires.
- [ ] Make the GHCR package public after the first `main` build if your platform pulls anonymously
      (*Package settings → Change visibility*).
- [ ] Record your own decisions as ADRs from `011` upwards (see `docs/adr/README.md`).
- [ ] Push a `v0.1.0` tag (it must match `.project-version`) when you are ready for a first
      release, then bump `.project-version` in the next pull request ([RELEASING.md](RELEASING.md)).

## Repository settings

`just configure-repository` (needs `gh` logged in as an admin, and `jq`) applies the settings this
project expects, then `just apply-rulesets`:

- squash-only merges with the pull request title as the commit subject, and deleted head branches;
- a read-only default workflow token that cannot approve pull requests;
- secret scanning and push protection, private vulnerability reporting, Dependabot alerts and
  security updates;
- GitHub Pages built by GitHub Actions, so the `Docs` job can publish the API reference;
- the `Managed:` rulesets: pull requests with green checks and signed commits for `main`, admin-only
  and immutable release tags.

Run it again at any time; it reports what it changed and leaves the rest alone.

## Private repositories

Generated repositories may be private. Some features are then unavailable on free plans, and are
skipped with a notice instead of failing:

| Feature | Private repository on a free plan |
|---|---|
| Build provenance attestation | skipped by `Publish` with a notice |
| GitHub Pages | skipped by `configure-repository`; `Docs` succeeds with a notice |
| Secret scanning and push protection | skipped by `configure-repository` |
| Private vulnerability reporting | public repositories only |

GHCR packages of private repositories are private too, so pulls need credentials.

## Removing the greetings demo

The `greetings` package is an example of an authenticated read and write. To remove it:

1. Delete `src/app/greetings/` and its `include_router` line in `src/app/main.py`.
2. Delete `tests/unit/test_greetings.py`, and replace the `/greetings/...` requests in the other tests
   and in `requests.http` with your own routes.
3. Run `just export-openapi`, then `just check`.

___

[Back to the README](../README.md)

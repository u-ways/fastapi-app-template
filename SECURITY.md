# Security policy

- [Reporting a vulnerability](#reporting-a-vulnerability)
- [Supported versions](#supported-versions)
- [How the repository is protected](#how-the-repository-is-protected)
- [Overriding a vulnerable dependency](#overriding-a-vulnerable-dependency)
- [Secrets](#secrets)

## Reporting a vulnerability

Please report vulnerabilities privately through this repository's
[security advisory form](../../security/advisories/new) (*Security → Report a vulnerability*). Do not open
a public issue. You can expect an acknowledgement within a week; fixes are released as a new patch
version.

## Supported versions

Only the latest release and the current `main` receive security fixes. Image tags are immutable once
released, so upgrade to the newest version rather than patching an old one.

## How the repository is protected

| Control | What it does |
|---|---|
| Shared security workflow | every pull request and `main` build runs SCA, SAST, secret, IaC, workflow, licence and container scans; `Security / Result` must pass |
| Rulesets | `main` changes only through pull requests with signed commits, linear history and green checks; release tags are immutable |
| Least-privilege CI | workflows default to no permissions, actions are pinned by commit SHA, and event data reaches scripts only through environment variables |
| Dependabot | weekly grouped version updates and security updates |
| Secret scanning | secret scanning and push protection are on where the plan allows |
| Hardened image | non-root UID 65534, distroless runtime, read-only root filesystem friendly |

## Overriding a vulnerable dependency

When a transitive dependency has a fixed release that its parent does not allow yet, pin the fixed
version in `pyproject.toml` and explain why, then re-lock:

```toml
[tool.uv]
constraint-dependencies = [
    "h11>=0.16.0",  # because: CVE-2025-43859
]
```

```sh
uv lock && just check
```

Remove the constraint once the parent allows the fixed version.

## Secrets

- Never commit secrets. `.env` is git-ignored and never enters the image; `.env.example` holds only
  placeholders.
- CI uses the short-lived job token only. Nothing needs a stored personal access token.
- Tokens, `Authorization` headers and query strings are never written to logs.

___

[Back to the README](README.md)

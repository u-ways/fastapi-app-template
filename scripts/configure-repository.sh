#!/usr/bin/env bash
# Apply the repository settings idempotently with the caller's gh login (admin needed), then the rulesets.
# Settings the repository's visibility or plan does not support are skipped with the reason. Every
# setting that changes is reported. Needs gh and jq.
set -euo pipefail

repository="${GITHUB_REPOSITORY:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}"
here="$(cd "$(dirname "$0")" && pwd)"

repo_json=$(gh api "repos/$repository")
visibility=$(jq -r .visibility <<<"$repo_json")
owner_type=$(jq -r .owner.type <<<"$repo_json")
owner=$(jq -r .owner.login <<<"$repo_json")
if [ "$owner_type" = Organization ]; then
    plan=$(gh api "orgs/$owner" --jq '.plan.name // "free"' 2>/dev/null || echo free)
else
    plan=$(gh api user --jq 'if .login == "'"$owner"'" then (.plan.name // "free") else "free" end' 2>/dev/null || echo free)
fi
advanced_security=$(jq -r '.security_and_analysis.advanced_security.status // "disabled"' <<<"$repo_json")
public=false
[ "$visibility" = public ] && public=true
echo "repository: $repository ($visibility, $plan plan)"

skip() { echo "skipped: $1 ($2)"; }
report() {
    if [ "$2" = "$3" ]; then echo "ok: $1 is $3"; else echo "changed: $1 $2 -> $3"; fi
}

# Merge settings.
patch=(-F allow_squash_merge=true -F allow_merge_commit=false -F allow_rebase_merge=false
    -F delete_branch_on_merge=true -F allow_auto_merge=true
    -f squash_merge_commit_title=PR_TITLE -f squash_merge_commit_message=PR_BODY)
for key in allow_squash_merge allow_merge_commit allow_rebase_merge delete_branch_on_merge allow_auto_merge; do
    case "$key" in allow_squash_merge | delete_branch_on_merge | allow_auto_merge) want=true ;; *) want=false ;; esac
    report "$key" "$(jq -r ".$key" <<<"$repo_json")" "$want"
done
report squash_merge_commit_title "$(jq -r .squash_merge_commit_title <<<"$repo_json")" PR_TITLE
report squash_merge_commit_message "$(jq -r .squash_merge_commit_message <<<"$repo_json")" PR_BODY

# Secret scanning and push protection: free on public repositories, paid (Advanced Security) otherwise.
if [ "$public" = true ] || [ "$advanced_security" = enabled ]; then
    for feature in secret_scanning secret_scanning_push_protection; do
        report "$feature" "$(jq -r ".security_and_analysis.$feature.status // \"disabled\"" <<<"$repo_json")" enabled
        patch+=(-f "security_and_analysis[$feature][status]=enabled")
    done
else
    skip "secret scanning and push protection" "a $visibility repository needs the paid secret protection features"
fi
gh api --method PATCH "repos/$repository" "${patch[@]}" >/dev/null

# The default workflow token is read-only and cannot approve pull requests.
workflow=$(gh api "repos/$repository/actions/permissions/workflow")
report default_workflow_permissions "$(jq -r .default_workflow_permissions <<<"$workflow")" read
report can_approve_pull_request_reviews "$(jq -r .can_approve_pull_request_reviews <<<"$workflow")" false
gh api --method PUT "repos/$repository/actions/permissions/workflow" \
    -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false >/dev/null

# Private vulnerability reporting exists for public repositories only.
if [ "$public" = true ]; then
    report private_vulnerability_reporting \
        "$(gh api "repos/$repository/private-vulnerability-reporting" --jq .enabled 2>/dev/null || echo false)" true
    gh api --method PUT "repos/$repository/private-vulnerability-reporting" >/dev/null
else
    skip "private vulnerability reporting" "GitHub offers it for public repositories only"
fi

# Dependabot alerts and security updates.
if gh api "repos/$repository/vulnerability-alerts" >/dev/null 2>&1; then alerts=true; else alerts=false; fi
report vulnerability_alerts "$alerts" true
gh api --method PUT "repos/$repository/vulnerability-alerts" >/dev/null
report automated_security_fixes \
    "$(gh api "repos/$repository/automated-security-fixes" --jq .enabled 2>/dev/null || echo false)" true
gh api --method PUT "repos/$repository/automated-security-fixes" >/dev/null

# Pages built by GitHub Actions; private repositories need a paid plan.
if [ "$public" = false ] && [ "$plan" = free ]; then
    skip "GitHub Pages" "a $visibility repository on the free plan cannot publish Pages"
elif pages=$(gh api "repos/$repository/pages" --jq .build_type 2>/dev/null); then
    report pages_build_type "$pages" workflow
    if [ "$pages" != workflow ]; then
        gh api --method PUT "repos/$repository/pages" -f build_type=workflow >/dev/null
    fi
else
    report pages_build_type none workflow
    gh api --method POST "repos/$repository/pages" -f build_type=workflow >/dev/null
fi

GITHUB_REPOSITORY="$repository" "$here/apply-rulesets.sh"

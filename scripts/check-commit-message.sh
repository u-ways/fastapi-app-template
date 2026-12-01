#!/usr/bin/env bash
# Check that the first line of a commit message or pull request title is a Conventional Commit:
#   <type>[(<scope>)][!]: <summary>   (at most 100 characters)
# Usage: scripts/check-commit-message.sh "<message>"
# The message is data: it is only compared, never evaluated. Compatible with bash 3.2.

message="${1-}"
first_line="${message%%$'\n'*}"
pattern='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([A-Za-z0-9._/-]+\))?!?: [^[:space:]].*$'
example='feat(health): add dependency checks'

if [ "${#first_line}" -gt 100 ]; then
    printf 'error: the first line is %s characters long; the limit is 100.\n' "${#first_line}" >&2
    exit 1
fi
if [[ "$first_line" =~ $pattern ]]; then
    exit 0
fi
printf 'error: not a Conventional Commit: %s\n' "$first_line" >&2
printf 'expected: <type>[(<scope>)][!]: <summary>, for example: %s\n' "$example" >&2
printf 'types: feat, fix, docs, style, refactor, perf, test, build, ci, chore, revert\n' >&2
exit 1

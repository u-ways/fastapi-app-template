#!/usr/bin/env bash
# Create or update every ruleset in .github/rulesets/ by name, with the caller's gh login (admin needed).
# Rulesets whose names lack the "Managed: " prefix are never touched. A ruleset counts as unchanged when
# every key the file sets has the same value on GitHub, after sorting rules by type and bypass actors by
# (actor_type, actor_id); fields and defaults that GitHub adds are ignored. Needs gh and jq.
set -euo pipefail

repository="${GITHUB_REPOSITORY:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}"
directory="${RULESETS_DIR:-.github/rulesets}"

# shellcheck disable=SC2016 # $want and $have are jq variables
subset='
def normalise:
  if type == "object" then
    with_entries(.value |= normalise)
    | if has("rules") then .rules |= sort_by(.type) else . end
    | if has("bypass_actors") then .bypass_actors |= sort_by(.actor_type, .actor_id) else . end
  elif type == "array" then map(normalise)
  else . end;
def covered($want; $have):
  if ($want | type) == "object" then
    ($have | type) == "object" and all($want | keys[]; . as $k | covered($want[$k]; $have[$k]))
  elif ($want | type) == "array" then
    ($have | type) == "array" and ($want | length) == ($have | length)
    and all(range(0; $want | length); . as $i | covered($want[$i]; $have[$i]))
  else $want == $have end;
covered($want | normalise; $have | normalise)
'

existing=$(gh api "repos/$repository/rulesets" --paginate --jq '.[] | [.id, .name] | @tsv')

for file in "$directory"/*.json; do
    name=$(jq -r .name "$file")
    case "$name" in
        "Managed: "*) ;;
        *)
            echo "error: $file is named '$name'; managed rulesets must start with 'Managed: '" >&2
            exit 1
            ;;
    esac
    id=$(printf '%s\n' "$existing" | awk -F '\t' -v name="$name" '$2 == name { print $1; exit }')
    if [ -z "$id" ]; then
        gh api --method POST "repos/$repository/rulesets" --input "$file" >/dev/null
        echo "created: $name"
        continue
    fi
    current=$(gh api "repos/$repository/rulesets/$id")
    if [ "$(jq -n --argjson want "$(cat "$file")" --argjson have "$current" "$subset")" = true ]; then
        echo "unchanged: $name"
    else
        gh api --method PUT "repos/$repository/rulesets/$id" --input "$file" >/dev/null
        echo "updated: $name"
    fi
done

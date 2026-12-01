"""Recording stubs for `gh`, `docker` and other commands, put first on PATH by script tests."""

import json
import shutil
from pathlib import Path

_GH = r"""#!/usr/bin/env bash
# gh stub: answers `gh api` from files in $STUB_DIR and records every call in $STUB_DIR/calls.
printf 'gh %s\n' "$*" >> "$STUB_DIR/calls"
if [ "$1" = release ]; then
    while [ $# -gt 0 ]; do
        if [ "$1" = --notes-file ]; then cat "$2" > "$STUB_DIR/notes"; fi
        shift
    done
    exit 0
fi
shift  # api
method=GET jq_expr="" path=""
while [ $# -gt 0 ]; do
    case "$1" in
        --method | -X) method="$2"; shift 2 ;;
        --jq | -q) jq_expr="$2"; shift 2 ;;
        --input | -f | -F | --field | --raw-field | -H) shift 2 ;;
        --paginate | --silent) shift ;;
        *) path="$1"; shift ;;
    esac
done
key="$(printf '%s %s' "$method" "$path" | sed 's|[/ ]|_|g')"
if [ -f "$STUB_DIR/$key.404" ]; then echo "gh: Not Found (HTTP 404)" >&2; exit 1; fi
counter="$STUB_DIR/$key.count"
n=$(( $(cat "$counter" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$counter"
file="$STUB_DIR/$key.$n"
[ -f "$file" ] || file="$STUB_DIR/$key"
if [ ! -f "$file" ]; then echo '{}'; exit 0; fi
if [ -n "$jq_expr" ]; then jq -r "$jq_expr" < "$file"; else cat "$file"; fi
"""

_RECORDER = r"""#!/usr/bin/env bash
# {name} stub: records the call; `buildx imagetools inspect` prints $STUB_DIR/digest and
# `image inspect` prints $STUB_DIR/image-id.
printf '{name} %s\n' "$*" >> "$STUB_DIR/calls"
if [ "$1 $2 $3" = "buildx imagetools inspect" ]; then
    if [ -f "$STUB_DIR/missing-image" ]; then echo "not found" >&2; exit 1; fi
    cat "$STUB_DIR/digest" 2>/dev/null || echo sha256:0000
fi
if [ "$1 $2" = "image inspect" ]; then cat "$STUB_DIR/image-id" 2>/dev/null; fi
exit 0
"""


class Stubs:
    """A directory of stub commands plus the files they answer from."""

    def __init__(self, root: Path, keep: tuple[str, ...] = ()) -> None:
        self.bin = root / "bin"
        self.dir = root / "stub"
        self.bin.mkdir(parents=True)
        self.dir.mkdir()
        (self.dir / "calls").touch()
        for tool in ("bash", "sed", "cat", "printf", "tr", "awk", "jq", "mktemp", "rm", "git", "env", "dirname",
                     "grep", "head", *keep):  # fmt: skip
            found = shutil.which(tool)
            if found and not (self.bin / tool).exists():
                (self.bin / tool).symlink_to(found)
        self._write("gh", _GH)
        self._write("docker", _RECORDER.replace("{name}", "docker"))

    def _write(self, name: str, text: str) -> None:
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)

    def answer(self, method: str, path: str, body: object, call: int | None = None) -> None:
        """Answer `gh api` for METHOD path (optionally only for the Nth call) with a JSON body."""
        key = f"{method} {path}".replace("/", "_").replace(" ", "_")
        name = f"{key}.{call}" if call else key
        (self.dir / name).write_text(body if isinstance(body, str) else json.dumps(body))

    def not_found(self, method: str, path: str) -> None:
        key = f"{method} {path}".replace("/", "_").replace(" ", "_")
        (self.dir / f"{key}.404").touch()

    def calls(self) -> list[str]:
        return (self.dir / "calls").read_text().splitlines()

    def env(self, **extra: str) -> dict[str, str]:
        return {"PATH": str(self.bin), "STUB_DIR": str(self.dir), "HOME": str(self.dir), **extra}

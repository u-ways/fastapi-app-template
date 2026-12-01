"""Export, check and publish the OpenAPI document.

Usage:
    python scripts/openapi.py export        write docs/api/openapi.json from the code
    python scripts/openapi.py check         fail with a diff when docs/api/openapi.json is out of date
    python scripts/openapi.py site <dir>    write a static ReDoc site (index.html, openapi.json) to <dir>
"""

import difflib
import json
import shutil
import sys
import tomllib
from pathlib import Path

from app import DISTRIBUTION
from app.docs import redoc_page
from app.main import create_app
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
DOCUMENT = ROOT / "docs" / "api" / "openapi.json"


def _shown(path: Path) -> Path:
    return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path


def generate(settings: Settings | None = None) -> str:
    """Render the document: sorted keys, two-space indent, trailing newline, fixed title and version."""
    settings = settings or Settings(
        auth_enabled=False, metrics_enabled=True, docs_enabled=True, otel_sdk_disabled=True, log_level="WARNING"
    )
    schema = create_app(settings).openapi()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    schema["info"]["title"] = DISTRIBUTION
    schema["info"]["version"] = (ROOT / ".project-version").read_text(encoding="utf-8").strip()
    schema["info"]["description"] = project["description"]
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def export() -> int:
    DOCUMENT.parent.mkdir(parents=True, exist_ok=True)
    DOCUMENT.write_text(generate(), encoding="utf-8")
    sys.stdout.write(f"wrote {_shown(DOCUMENT)}\n")
    return 0


def check() -> int:
    expected = generate()
    actual = DOCUMENT.read_text(encoding="utf-8") if DOCUMENT.exists() else ""
    if actual == expected:
        sys.stdout.write(f"{_shown(DOCUMENT)} is up to date\n")
        return 0
    diff = difflib.unified_diff(
        actual.splitlines(keepends=True), expected.splitlines(keepends=True), "committed", "generated"
    )
    sys.stdout.writelines(diff)
    sys.stderr.write(f"error: {_shown(DOCUMENT)} is out of date; run: just export-openapi\n")
    return 1


def site(target: Path) -> int:
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(DOCUMENT, target / "openapi.json")
    title = json.loads(DOCUMENT.read_text(encoding="utf-8"))["info"]["title"]
    (target / "index.html").write_text(redoc_page(f"{title} API", "openapi.json"), encoding="utf-8")
    sys.stdout.write(f"wrote {target}/index.html and {target}/openapi.json\n")
    return 0


def main(argv: list[str]) -> int:
    match argv:
        case ["export"]:
            return export()
        case ["check"]:
            return check()
        case ["site", directory]:
            return site(Path(directory))
        case _:
            sys.stderr.write(__doc__ or "")
            return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

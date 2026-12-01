"""Entry point: `python -m app` validates the settings, then serves the app with uvicorn."""

import re
import signal
import sys
from types import FrameType

import uvicorn
from pydantic import ValidationError
from pydantic_settings import SettingsError

from app.settings import Settings, env_name

_FIELD = re.compile(r'field "([^"]+)"')


def settings_errors(exc: ValidationError | SettingsError) -> list[str]:
    """Return one `invalid setting <ENV>: <message>` line per problem, without a traceback."""
    if isinstance(exc, ValidationError):
        return [f"invalid setting {env_name(tuple(error['loc']))}: {error['msg']}" for error in exc.errors()]
    match = _FIELD.search(str(exc))
    name = match.group(1).upper() if match else "SETTINGS"
    return [f"invalid setting {name}: the value cannot be parsed"]


def load_settings() -> Settings | None:
    """Load the settings, or print every problem to stderr and return None."""
    try:
        return Settings()
    except (ValidationError, SettingsError) as exc:
        for line in settings_errors(exc):
            sys.stderr.write(line + "\n")
        return None


def _ignore(signum: int, frame: FrameType | None) -> None:
    """Swallow the signal that uvicorn re-raises after its graceful shutdown, so the process exits 0."""


def main() -> int:
    settings = load_settings()
    if settings is None:
        return 2
    # uvicorn restores the previous handlers after shutdown and re-raises the signal it caught.
    # With Python's default SIGTERM handler a child process would then die with status -15.
    signal.signal(signal.SIGTERM, _ignore)
    signal.signal(signal.SIGINT, _ignore)
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
        timeout_graceful_shutdown=settings.shutdown_grace_seconds,
        server_header=False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

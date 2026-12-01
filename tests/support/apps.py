"""Helpers that build apps and settings for in-process tests."""

import asyncio
import json
from typing import Any

from app.health.models import Status
from app.settings import Settings


def anonymous_settings(**overrides: Any) -> Settings:
    """Settings with authentication disabled and fixed build metadata."""
    values: dict[str, Any] = {
        "auth_enabled": False,
        "build_version": "1.2.3",
        "build_sha": "a" * 40,
        "build_date": "2026-12-01T00:00:00Z",
    }
    values.update(overrides)
    return Settings(**values)


class StaticCheck:
    """A health check with a fixed outcome: a status, an exception, or a hang."""

    def __init__(self, name: str, status: Status = Status.UP, error: Exception | None = None, hang: bool = False):
        self.name = name
        self.description = f"static {name}"
        self.status = status
        self.error = error
        self.hang = hang
        self.calls = 0

    async def check(self) -> Status:
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.hang:
            await asyncio.Event().wait()
        return self.status


def wide_events(output: str) -> list[dict[str, Any]]:
    """Return the wide events among captured JSON log lines."""
    lines = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    return [line for line in lines if line.get("event.type") == "wide_event"]

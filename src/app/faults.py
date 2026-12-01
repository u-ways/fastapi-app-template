"""Deterministic fault injection for delivery drills: every Nth eligible request answers 500."""

import json

from starlette.types import ASGIApp, Receive, Scope, Send

from app.context import add_fields
from app.paths import is_operational

FAULT_CODE = "FAULT_INJECTED"


class FaultInjectionMiddleware:
    """Fails every `every`-th eligible request. It sits inside authentication, so only authenticated,
    non-operational requests are counted; the count is per process."""

    def __init__(self, app: ASGIApp, every: int) -> None:
        self.app = app
        self.every = every
        self.count = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.every <= 0 or is_operational(scope):
            await self.app(scope, receive, send)
            return
        self.count += 1
        if self.count % self.every:
            await self.app(scope, receive, send)
            return
        add_fields({"error.code": FAULT_CODE, "error.message": f"injected fault (FAULT_EVERY={self.every})"})
        body = json.dumps({"detail": "Injected fault"}).encode()
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": 500, "headers": headers})
        await send({"type": "http.response.body", "body": body})

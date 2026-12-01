"""Test stubs on one port, standard library only: an OTLP/HTTP receiver and a slow dependency.

    POST /v1/traces, /v1/metrics, /v1/logs   record the body and answer 200 (OTLP/HTTP)
    GET  /delay?seconds=N                    sleep N seconds (at most 10), then answer 200
    GET  /records                            the recorded bodies as JSON, base64-encoded per path
    GET  /health                             200

Run in a thread with `serve(host, port)`, or as a process: `python stub_server.py --host H --port P`.
"""

import argparse
import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

OTLP_PATHS = ("/v1/traces", "/v1/metrics", "/v1/logs")


class StubHandler(BaseHTTPRequestHandler):
    """Serves the stub endpoints; recorded bodies live on the server object."""

    protocol_version = "HTTP/1.1"
    server: StubServer

    def _reply(self, status: int, body: bytes = b"", content_type: str = "text/plain") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if path not in OTLP_PATHS:
            self._reply(404)
            return
        with self.server.lock:
            self.server.records[path].append(base64.b64encode(body).decode())
        self._reply(200, content_type="application/x-protobuf")

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/delay":
            seconds = float(parse_qs(url.query).get("seconds", ["1"])[0])
            time.sleep(min(seconds, 10.0))
            self._reply(200, b"ok")
        elif url.path == "/records":
            with self.server.lock:
                body = json.dumps(self.server.records).encode()
            self._reply(200, body, "application/json")
        elif url.path == "/health":
            self._reply(200, b"ok")
        else:
            self._reply(404)

    def log_message(self, format: str, *args: object) -> None:
        """Stay quiet: the tests read the service's logs, not the stubs'."""


class StubServer(ThreadingHTTPServer):
    """A threading HTTP server that keeps the recorded OTLP bodies."""

    daemon_threads = True

    def __init__(self, address: tuple[str, int]) -> None:
        super().__init__(address, StubHandler)
        self.lock = threading.Lock()
        self.records: dict[str, list[str]] = {path: [] for path in OTLP_PATHS}


def serve(host: str = "127.0.0.1", port: int = 0) -> StubServer:
    """Start the stubs in a daemon thread and return the server (its port is `server_address[1]`)."""
    server = StubServer((host, port))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    arguments = parser.parse_args()
    StubServer((arguments.host, arguments.port)).serve_forever()


if __name__ == "__main__":
    main()

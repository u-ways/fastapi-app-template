"""Container health probe: `python -m app.probe` exits 0 when liveness answers 200, otherwise 1."""

import http.client
import os
import sys


def probe(port: int, timeout: float = 2.0) -> int:
    """Return 0 when `GET /health/liveness` on 127.0.0.1:<port> answers 200, otherwise 1."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/health/liveness")
        return 0 if connection.getresponse().status == 200 else 1
    except OSError:
        return 1
    finally:
        connection.close()


def main() -> int:
    try:
        port = int(os.environ.get("PORT", "8080"))
    except ValueError:
        return 1
    return probe(port)


if __name__ == "__main__":
    sys.exit(main())

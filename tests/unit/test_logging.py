"""Tests for the JSON log formatter and logging set-up."""

import io
import json
import logging
import re
import sys
from collections.abc import Iterator

import pytest
from opentelemetry.sdk.trace import TracerProvider

from app.logs import JsonFormatter, configure_logging

RFC3339_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


@pytest.fixture
def capture() -> Iterator[tuple[logging.Logger, io.StringIO]]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("svc", "1.2.3"))
    logger = logging.getLogger("test.logging")
    logger.addHandler(handler)
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    yield logger, stream
    logger.removeHandler(handler)


def lines(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_should_write_one_json_line_with_the_required_keys(capture: tuple[logging.Logger, io.StringIO]) -> None:
    logger, stream = capture
    logger.warning("hello %s", "world", extra={"feature": "greetings"})
    (line,) = lines(stream)
    assert line["message"] == "hello world", "the message is formatted"
    assert line["level"] == "WARN", "WARNING is written as WARN"
    assert line["logger"] == "test.logging", "the logger name is kept"
    assert line["service.name"] == "svc", "service.name is set"
    assert line["service.version"] == "1.2.3", "service.version is set"
    assert line["feature"] == "greetings", "extra fields are merged"
    assert RFC3339_UTC.match(str(line["timestamp"])), "timestamp is RFC 3339 UTC with milliseconds"
    assert "trace.id" not in line, "no trace ids outside a span"


def test_should_add_trace_and_span_ids_inside_a_span(capture: tuple[logging.Logger, io.StringIO]) -> None:
    logger, stream = capture
    tracer = TracerProvider().get_tracer("test")
    with tracer.start_as_current_span("work") as span:
        logger.info("inside")
        context = span.get_span_context()
    (line,) = lines(stream)
    assert line["trace.id"] == format(context.trace_id, "032x"), "trace.id is the span's trace"
    assert line["span.id"] == format(context.span_id, "016x"), "span.id is the span's id"


def test_should_add_the_exception_class(capture: tuple[logging.Logger, io.StringIO]) -> None:
    logger, stream = capture
    try:
        raise KeyError("missing")
    except KeyError:
        logger.exception("failed")
    (line,) = lines(stream)
    assert line["exception.class"] == "KeyError", "exception.class names the exception"
    assert "KeyError" in str(line["exception.stacktrace"]), "the stack trace is included"


def test_should_configure_the_root_logger_once(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "svc", "1.0.0")
    configure_logging("INFO", "svc", "1.0.0")
    logging.getLogger("uvicorn.error").info("started")
    output = capsys.readouterr().out.splitlines()
    assert len(output) == 1, "one handler only, even after two calls"
    assert json.loads(output[0])["logger"] == "uvicorn.error", "uvicorn's logger reaches the JSON handler"


def test_should_silence_the_access_log(capsys: pytest.CaptureFixture[str]) -> None:
    # Given uvicorn's default logging, as the uvicorn CLI (`just run-app`) installs it
    logging.getLogger("uvicorn.access").addHandler(logging.StreamHandler(sys.stdout))
    # When the app configures logging
    configure_logging("INFO", "svc", "1.0.0")
    logging.getLogger("uvicorn.access").info('127.0.0.1:1234 - "GET /greetings/ada?secret=x HTTP/1.1" 200')
    # Then no access line reaches stdout, so every line stays JSON
    assert not logging.getLogger("uvicorn.access").hasHandlers(), "uvicorn sees no access log handler"
    assert capsys.readouterr().out == "", "the wide event is the only per-request line"

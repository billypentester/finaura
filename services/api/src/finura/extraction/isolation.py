"""Run PDF parsing in a separate, resource-limited process.

A hostile or broken PDF can make a parser loop, allocate unbounded memory or
crash. Parsing therefore happens in a spawned child process with an address
space limit and a wall-clock timeout; the API process only ever receives a
result or an ``ExtractionFailure``.
"""

import logging
import multiprocessing
import resource
from collections.abc import Callable
from multiprocessing.connection import Connection
from typing import Any

from finura.extraction.types import ExtractionFailure

logger = logging.getLogger(__name__)

_RESULT_GRACE_SECONDS = 5


def _child(
    connection: Connection,
    function: Callable[[Any], Any],
    argument: Any,  # noqa: ANN401 - any picklable value
    memory_limit_bytes: int,
) -> None:
    resource.setrlimit(resource.RLIMIT_AS, (memory_limit_bytes, memory_limit_bytes))
    try:
        result = function(argument)
    except ExtractionFailure as failure:
        connection.send(("failure", (failure.code, failure.message)))
    except MemoryError:
        connection.send(("failure", ("extraction_memory_limit", "The PDF needs too much memory.")))
    except Exception:
        logging.getLogger(__name__).exception("unexpected extraction error")
        connection.send(("failure", ("extraction_error", "The PDF could not be processed.")))
    else:
        connection.send(("ok", result))
    finally:
        connection.close()


def run_isolated[T, R](
    function: Callable[[T], R],
    argument: T,
    *,
    timeout_seconds: float,
    memory_limit_bytes: int,
) -> R:
    """Call ``function(argument)`` in a child process and return its result.

    ``function`` must be a module-level function; ``argument`` and the result
    must be picklable. Raises ``ExtractionFailure`` on any failure.
    """
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(
        target=_child,
        args=(sender, function, argument, memory_limit_bytes),
        daemon=True,
    )
    process.start()
    sender.close()
    try:
        if not receiver.poll(timeout_seconds):
            raise ExtractionFailure(
                "extraction_timeout",
                f"Processing the PDF took longer than {timeout_seconds:g} seconds.",
            )
        try:
            status, payload = receiver.recv()
        except EOFError as exc:
            process.join(_RESULT_GRACE_SECONDS)
            logger.warning("extraction process died", extra={"exit_code": process.exitcode})
            raise ExtractionFailure(
                "extraction_crashed", "The PDF parser stopped unexpectedly."
            ) from exc
    finally:
        receiver.close()
        if process.is_alive():
            process.kill()
        process.join(_RESULT_GRACE_SECONDS)

    if status == "ok":
        result: R = payload
        return result
    code, message = payload
    raise ExtractionFailure(code, message)

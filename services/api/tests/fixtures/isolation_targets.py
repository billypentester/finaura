"""Module-level functions for exercising ``extraction.isolation`` (they run in a child)."""

import os
import time

from finura.extraction.types import ExtractionFailure


def echo(value: int) -> int:
    return value * 2


def sleep_forever(_: object) -> None:
    time.sleep(3600)


def crash(_: object) -> None:
    os._exit(3)


def allocate(megabytes: int) -> int:
    return len(bytearray(megabytes * 1024 * 1024))


def fail_cleanly(_: object) -> None:
    raise ExtractionFailure("custom_code", "custom message")


def fail_unexpectedly(_: object) -> None:
    raise RuntimeError("secret internal detail")

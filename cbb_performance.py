"""Server-side CBB load timings, without UI or model side effects."""

from contextlib import contextmanager
import logging
from time import perf_counter

LOGGER = logging.getLogger("first_five_edge.cbb")
LOGGER.setLevel(logging.INFO)


@contextmanager
def cbb_load_stage(stage):
    started = perf_counter()
    try:
        yield
    finally:
        LOGGER.info("CBB load stage=%s elapsed_ms=%.1f", stage, (perf_counter() - started) * 1000)

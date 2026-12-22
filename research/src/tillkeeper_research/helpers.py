"""Processes that share the work."""

from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

NUMBER = 3


def helpers() -> ProcessPoolExecutor:
    """Start clean processes. A copy of a process that uses Polars can wait for itself forever."""
    return ProcessPoolExecutor(NUMBER, mp_context=get_context("spawn"))

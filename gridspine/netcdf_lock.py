"""
The lock gridspine holds while it reads a netCDF file.

HDF5 is not thread-safe: two threads inside it at once end the process. A host
that reads or writes netCDF files on other threads hands its own lock over
with ``use_lock``; without one (the CLI, a script) ``netcdf_lock`` does
nothing. The lock must be re-entrant: a host may call gridspine while holding it.
"""

from contextlib import nullcontext

_lock = None


def use_lock(lock) -> None:
    """
    Hold ``lock`` around every read from now on. A second, different lock is
    refused: with two, neither keeps the other's threads out.
    """
    global _lock
    if _lock is not None and _lock is not lock:
        raise RuntimeError(
            "gridspine already holds another netCDF lock in this process"
        )
    _lock = lock


def netcdf_lock():
    """The host's lock, or a context that does nothing. Call it at each read."""
    return nullcontext() if _lock is None else _lock

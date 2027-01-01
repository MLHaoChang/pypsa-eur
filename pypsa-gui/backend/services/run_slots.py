"""Decide how many more equal jobs can start from a single resource snapshot."""

from __future__ import annotations

import ctypes
import os
import re
from pathlib import Path
import subprocess
import sys
from dataclasses import dataclass

GB = 10**9


@dataclass(frozen=True)
class Readings:
    available_bytes: int | None
    cores: int | None


@dataclass(frozen=True)
class Running:
    """A run's own peak bytes and the resident bytes of all its processes."""

    peak_bytes: int | None
    resident_bytes: int = 0
    threads: int = 1
    project: str | None = None
    helpers: int = 1


@dataclass(frozen=True)
class Decision:
    starts: int
    reason: str


def _valid(value, minimum=0):
    return type(value) is int and minimum <= value < 2**63


def run_slots(
    readings: Readings,
    *,
    limit: int = 1,
    last_peak_bytes: int | None = None,
    template_peak_bytes: int | None = None,
    threads_per_run: int = 1,
    helpers_per_run: int = 1,
    helper_bytes: int = 400_000_000,
    reserve_bytes: int = 4 * GB,
    running: tuple[Running, ...] = (),
    project: str | None = None,
    waiting_projects: tuple[str | None, ...] = (),
) -> Decision:
    """Additional starts for the project at the front of the queue.

    Supply a consistent snapshot (including just-admitted jobs with zero
    resident bytes). Count only resident bytes already charged to the reading,
    never shared memory twice. Keep each job's peak until it exits. The caller
    owns FIFO order, caps by pending work and must serialize admission.
    Peak estimates cover the run's own process. Resident bytes include all
    its processes. One helper runs inline. Higher counts use that many helper
    processes, each costing helper_bytes. Solver threads and helpers use the
    cores in turn.
    Supply the project IDs of waiting and running jobs. The waiting list may
    include the candidate. Keep a place for another waiting project with no
    running job. An idle queue or a candidate known to have no running job
    can take the last place. Use None for an unknown project ID.
    """
    if not _valid(limit, 1):
        return Decision(0, "Administrator limit is zero or invalid.")
    available, cores = readings.available_bytes, readings.cores
    peak = last_peak_bytes if last_peak_bytes is not None else template_peak_bytes
    missing = (
        not _valid(available)
        or not _valid(reserve_bytes)
        or not _valid(cores, 1)
        or not _valid(threads_per_run, 1)
        or not _valid(helpers_per_run, 1)
        or not _valid(helper_bytes)
        or not _valid(peak, 1)
        or any(
            not _valid(job.peak_bytes, 1)
            or not _valid(job.resident_bytes)
            or not _valid(job.threads, 1)
            or not _valid(job.helpers, 1)
            for job in running
        )
    )
    if missing:
        return Decision(
            int(not running),
            "Missing or invalid readings: one at a time. Memory may not be enough.",
        )

    helper_peak = _helper_processes(helpers_per_run) * helper_bytes
    cpu_reason = "solver threads and cores"
    memory_reason = "memory including helpers" if helper_peak else "memory"
    if helpers_per_run > threads_per_run:
        cpu_reason = "solver threads, helpers and cores"
    growth, held_cores = 0, 0
    for job in running:
        total_peak = job.peak_bytes + _helper_processes(job.helpers) * helper_bytes
        growth += max(0, total_peak - job.resident_bytes)
        held_cores += max(job.threads, job.helpers)
        if total_peak > max(job.peak_bytes, job.resident_bytes):
            memory_reason = "memory including helpers"
        if job.helpers > job.threads:
            cpu_reason = "solver threads, helpers and cores"
    peak += helper_peak
    by_memory = (available - reserve_bytes - growth) // peak
    by_cpu = (cores - 1 - held_cores) // max(threads_per_run, helpers_per_run)
    starts, reason = min(
        (limit - len(running), "administrator limit"),
        (by_cpu, cpu_reason),
        (by_memory, memory_reason),
    )
    if starts <= 0:
        if running:
            return Decision(0, f"Start none: {reason} leaves no room for another run.")
        return Decision(
            1, f"One at a time: limited by {reason}. Memory may not be enough."
        )
    running_projects = {job.project for job in running}
    unserved_waiter = any(
        not waiter or (waiter != project and waiter not in running_projects)
        for waiter in waiting_projects
    )
    can_take_last_place = not running or (
        project and project not in running_projects and all(running_projects)
    )
    if unserved_waiter and (starts > 1 or not can_take_last_place):
        starts -= 1
        reason += ", one place kept for another project"
    return Decision(
        starts,
        f"Start {starts}: {_gb(available)} available, {_gb(peak)} each. Limited by {reason}.",
    )


def _helper_processes(helpers: int) -> int:
    return helpers if helpers > 1 else 0


def _gb(size):
    if 0 < size < GB / 10:
        return "under 0.1 GB"
    return f"{round(size / GB, 1):g} GB"


def _number(text, minimum=0):
    value = int(text)
    if not _valid(value, minimum):
        raise ValueError("Invalid system reading")
    return value


def _read(path):
    return path.read_text(encoding="utf-8").strip()


def _present(path):
    try:
        _read(path)
    except FileNotFoundError:
        return False
    return True


def _groups():
    """Yield leaf through root for the current process, including v1 hybrids."""
    memberships = {}
    for row in _read(Path("/proc/self/cgroup")).splitlines():
        _, controllers, location = row.split(":", 2)
        path = Path(location)
        if not path.is_absolute() or ".." in path.parts:
            raise ValueError("Invalid cgroup membership")
        for controller in controllers.split(","):
            if controller in {"", "cpu", "memory"}:
                memberships[controller] = path
    if not memberships:
        raise ValueError("Missing cgroup membership")
    unified_resources = {"memory", "cpu"}.difference(memberships)
    mounts = _read(Path("/proc/self/mountinfo")).splitlines()
    for row in mounts:
        before, after = row.split(" - ", 1)
        kind, _, options = after.split()[:3]
        if kind not in {"cgroup", "cgroup2"}:
            continue
        root, mount = map(Path, before.split()[3:5])
        if not mount.is_absolute() or not root.is_absolute():
            raise ValueError("Invalid cgroup mount")
        controllers = [""] if kind == "cgroup2" else options.split(",")
        for controller in controllers:
            if controller not in memberships:
                continue
            path = memberships.pop(controller)
            # A private cgroup namespace reports paths relative to its own root.
            relative = path.relative_to(root if path.is_relative_to(root) else "/")
            here = mount / relative
            while True:
                # A real v2 hierarchy root (unlike a namespace root) has
                # cgroup.controllers but no cgroup.type or resource maxima.
                if (
                    not controller
                    and here == mount
                    and root == Path("/")
                    and not _present(here / "memory.max")
                    and not _present(here / "cpu.max")
                    and not _present(here / "cgroup.type")
                    and _present(here / "cgroup.controllers")
                ):
                    break
                resources = {controller} if controller else unified_resources
                if not controller:
                    # A controller may be disabled at this level alone. Never
                    # discard a readable limit or mask a missing advertised one.
                    resources = {
                        name
                        for name in resources
                        if _present(here / f"{name}.max")
                        or name in _read(here / "cgroup.controllers").split()
                    }
                elif (
                    controller == "cpu"
                    and here == mount
                    and root == Path("/")
                    and not _present(here / "cpu.cfs_quota_us")
                    and not _present(here / "cpu.cfs_period_us")
                ):
                    # v1 has no CFS quota at the hierarchy root.
                    break
                yield resources, not controller, here
                if here == mount:
                    break
                here = here.parent
    if memberships:
        raise ValueError("Missing cgroup mount")


def _memory_room(directory, unified):
    text = _read(directory / ("memory.max" if unified else "memory.limit_in_bytes"))
    if unified and text == "max":
        return None
    limit = _number(text)
    used = _number(
        _read(directory / ("memory.current" if unified else "memory.usage_in_bytes"))
    )
    # Allow only inactive file cache as reclaimable, not anonymous memory.
    field = "inactive_file" if unified else "total_inactive_file"
    try:
        stats = _read(directory / "memory.stat")
    except FileNotFoundError:
        stats = ""
    cache = re.search(rf"^{field} (\d+)$", stats, re.M)
    reclaimable = _number(cache[1]) if cache else 0
    if reclaimable > used:
        reclaimable = 0
    return max(0, limit - used + reclaimable)


def _quota(directory, unified):
    if unified:
        quota, period = _read(directory / "cpu.max").split()
        unlimited = quota == "max"
    else:
        quota = _read(directory / "cpu.cfs_quota_us")
        period = _read(directory / "cpu.cfs_period_us")
        unlimited = quota == "-1"
    interval = _number(period, 1)
    return None if unlimited else max(1, _number(quota, 1) // interval)


def _linux(cores):
    available = re.search(
        r"^MemAvailable:\s+(\d+) kB$", _read(Path("/proc/meminfo")), re.M
    )
    if not available:
        return Readings(None, cores)
    memory = _number(available[1]) * 1024
    if hasattr(os, "sched_getaffinity"):
        affinity = len(os.sched_getaffinity(0))
        cores = min(cores, affinity) if cores is not None else affinity
    for resources, unified, directory in _groups():
        if "memory" in resources:
            room = _memory_room(directory, unified)
            if room is not None:
                memory = min(memory, room)
        if "cpu" in resources:
            quota = _quota(directory, unified)
            if quota is not None and cores is not None:
                cores = min(cores, quota)
    return Readings(memory, cores)


def _mac_memory():
    output = subprocess.check_output(["/usr/bin/vm_stat"], text=True, timeout=2)
    size = re.search(r"page size of (\d+) bytes", output)
    if not size:
        return None
    counts = dict(re.findall(r"^Pages (\w+):\s+(\d+)\.$", output, re.M))
    return _number(size[1], 1) * sum(
        _number(counts[name]) for name in ("free", "inactive", "speculative")
    )


def _windows_memory():
    class Status(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_uint32),
            ("dwMemoryLoad", ctypes.c_uint32),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("other", ctypes.c_uint64 * 5),
        ]

    status = Status(dwLength=ctypes.sizeof(Status))
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return status.ullAvailPhys
    return None


def read_resources() -> Readings:
    """Read available bytes and effective logical CPUs. Uncertainty serializes."""
    try:
        cores = os.cpu_count()
        if sys.platform == "linux":
            return _linux(cores)
        if sys.platform == "darwin":
            return Readings(_mac_memory(), cores)
        if sys.platform == "win32":
            return Readings(_windows_memory(), cores)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        pass
    return Readings(None, None)

"""Additional starts, given a snapshot taken with the dispatch lock held."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from services import run_slots as slots

GB = 10**9


def capacity(memory=16, cores=100, **values):
    inputs = {"limit": 100, "template_peak_bytes": GB, **values}
    return slots.run_slots(slots.Readings(memory * GB, cores), **inputs)


@pytest.mark.parametrize("memory,small,large", [(16, 12, 2), (32, 28, 4), (64, 60, 10)])
def test_available_less_four_gb(memory, small, large):
    assert capacity(memory).starts == small
    assert capacity(memory, template_peak_bytes=6 * GB).starts == large


def test_last_peak_beats_template_and_reason_explains_memory():
    decision = capacity(11, reserve_bytes=2 * GB, last_peak_bytes=3 * GB)
    assert decision == capacity(11, reserve_bytes=2 * GB, last_peak_bytes=3 * GB)
    assert decision.starts == 3
    assert "11 GB" in decision.reason and "3 GB" in decision.reason
    assert "memory" in decision.reason.lower()


def test_thread_and_administrator_limits():
    assert capacity(cores=8, threads_per_run=2).starts == 3
    assert capacity(cores=8, threads_per_run=2, limit=2).starts == 2
    assert capacity(cores=8, threads_per_run=2, limit=2, memory=5).starts == 1
    assert capacity(limit=0).starts == 0
    assert "administrator" in capacity(limit=2).reason.lower()
    assert "core" in capacity(cores=8, threads_per_run=2).reason.lower()


def test_candidate_helpers_limit_memory_and_cores():
    cores = capacity(memory=12, cores=4, helpers_per_run=3)
    assert cores.starts == 1
    assert "helpers" in cores.reason and "cores" in cores.reason
    assert "2.2 GB each" in cores.reason
    assert capacity(memory=12, cores=4, helpers_per_run=1).starts == 3

    memory = capacity(memory=6, cores=4, helpers_per_run=3)
    assert memory.starts == 1
    assert "memory" in memory.reason and "helpers" in memory.reason
    assert "one at a time" in memory.reason.lower()

    assert capacity(memory=12, helpers_per_run=1).starts == 8
    assert capacity(memory=12, helpers_per_run=3).starts == 3
    assert capacity(memory=12, helpers_per_run=3, helper_bytes=GB).starts == 2


def test_solver_threads_and_helpers_use_the_same_cores_in_turn():
    assert capacity(cores=7, threads_per_run=3, helpers_per_run=3).starts == 2
    assert capacity(cores=9, threads_per_run=4, helpers_per_run=3).starts == 2
    running = (slots.Running(GB, threads=2, helpers=3),)
    decision = capacity(cores=7, running=running)
    assert decision.starts == 3
    assert "helpers" in decision.reason and "cores" in decision.reason


def test_running_helper_growth_counts_resident_bytes_of_all_processes():
    running = (slots.Running(GB, resident_bytes=1_800_000_000, helpers=3),)
    decision = slots.run_slots(
        slots.Readings(7_100_000_000, 32),
        limit=32,
        template_peak_bytes=GB,
        running=running,
    )
    assert decision.starts == 2
    assert "memory" in decision.reason and "helpers" in decision.reason


@pytest.mark.parametrize("invalid", [0, -1, 1.5, True])
def test_invalid_helper_readings_serialize(invalid):
    assert capacity(helpers_per_run=invalid).starts == 1
    assert capacity(running=(slots.Running(GB, helpers=invalid),)).starts == 0


def test_account_for_running_jobs_only_once():
    # Two running jobs have used 3 GB of their combined 8 GB peak.
    running = (slots.Running(6 * GB, 3 * GB, 4), slots.Running(2 * GB))
    assert capacity(11, running=running).starts == 2
    assert capacity(11, running=running, cores=7).starts == 1
    assert capacity(11, running=running, limit=3).starts == 1
    assert capacity(11, running=running, limit=1).starts == 0
    assert capacity(2, running=running).starts == 0
    assert capacity(6, running=(slots.Running(GB, 2 * GB),)).starts == 2


def test_new_start_cannot_get_the_same_place_twice():
    assert capacity(6, last_peak_bytes=2 * GB).starts == 1
    assert (
        capacity(6, last_peak_bytes=2 * GB, running=(slots.Running(2 * GB),)).starts
        == 0
    )


def test_fairness_reserves_the_last_place_without_starving_an_idle_queue():
    inputs = dict(project="A", waiting_projects=("B",))
    assert capacity(limit=1, **inputs).starts == 1
    decision = capacity(limit=3, **inputs)
    assert decision.starts == 2 and "project" in decision.reason
    assert capacity(limit=2, running=(slots.Running(GB),), **inputs).starts == 0


def test_small_machine_warns_and_starts_only_when_idle():
    decision = capacity(memory=0, cores=1)
    assert (
        decision.starts == 1 and "memory may not be enough" in decision.reason.lower()
    )
    assert capacity(memory=0, cores=1, running=(slots.Running(GB),)).starts == 0
    assert capacity(cores=1).starts == 1


@pytest.mark.parametrize("value", [None, -1, float("nan"), float("inf"), True, 10**500])
def test_unusable_readings_do_not_allow_parallel_starts(value):
    for readings in (slots.Readings(value, 16), slots.Readings(16 * GB, value)):
        decision = slots.run_slots(readings, limit=10, last_peak_bytes=GB)
        assert decision.starts == 1 and "missing" in decision.reason.lower()
        assert (
            slots.run_slots(
                readings, limit=10, last_peak_bytes=GB, running=(slots.Running(GB),)
            ).starts
            == 0
        )


def test_missing_and_invalid_inputs():
    assert slots.run_slots(slots.Readings(None, None), limit=8).starts == 1
    assert capacity(template_peak_bytes=None).starts == 1
    assert capacity(template_peak_bytes=0).starts == 1
    assert capacity(running=(slots.Running(None),)).starts == 0
    assert capacity(running=(slots.Running(GB, -1),)).starts == 0
    assert capacity(threads_per_run=0).starts == 1
    assert capacity(reserve_bytes=-1).starts == 1
    for limit in (-2, float("nan"), 10**500, True):
        assert capacity(limit=limit).starts == 0


def linux(monkeypatch, group, mounts, files):
    readings = {
        "/proc/meminfo": "MemFree: 12 kB\nMemAvailable: 19531250 kB\n",
        "/proc/self/cgroup": group,
        "/proc/self/mountinfo": mounts,
        **files,
    }

    def read(path, **kwargs):
        if str(path) not in readings:
            raise FileNotFoundError(path)
        return readings[str(path)]

    monkeypatch.setattr(slots.sys, "platform", "linux")
    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr(slots.os, "cpu_count", lambda: 16)
    monkeypatch.setattr(
        slots.os, "sched_getaffinity", lambda pid: set(range(10)), raising=False
    )
    return slots.read_resources()


V2 = "30 12 0:28 /tenant /cg ro - cgroup2 cgroup rw"


def test_v2_parent_memory_and_child_cpu_quota(monkeypatch):
    files = {
        "/cg/memory.max": str(10 * GB),
        "/cg/memory.current": str(7 * GB),
        "/cg/memory.stat": f"inactive_file {GB}\n",
        "/cg/cpu.max": "max 100000",
        "/cg/job/memory.max": "max",
        "/cg/job/cpu.max": "250000 100000",
    }
    assert linux(monkeypatch, "0::/tenant/job", V2, files) == slots.Readings(4 * GB, 2)


def test_v1_separate_controller_mounts_and_namespace_root(monkeypatch):
    mounts = """31 12 0:28 /docker/id /memory rw - cgroup cgroup rw,memory
32 12 0:29 /docker/id /cpu rw - cgroup cgroup rw,cpu,cpuacct"""
    files = {
        "/memory/memory.limit_in_bytes": str(8 * GB),
        "/memory/memory.usage_in_bytes": str(5 * GB),
        "/memory/memory.stat": f"total_inactive_file {2 * GB}\n",
        "/cpu/cpu.cfs_quota_us": "300000",
        "/cpu/cpu.cfs_period_us": "100000",
    }
    assert linux(
        monkeypatch, "5:memory:/\n3:cpu,cpuacct:/", mounts, files
    ) == slots.Readings(5 * GB, 3)


def test_missing_or_corrupt_container_limit_never_uses_host_alone(monkeypatch):
    for files in ({}, {"/cg/memory.max": "bad"}, {"/cg/memory.max": "100"}):
        assert linux(monkeypatch, "0::/", V2, files).available_bytes is None
    assert linux(monkeypatch, "0::/job", "", {}).available_bytes is None


def test_unlimited_group_still_respects_affinity_and_available_memory(monkeypatch):
    files = {"/cg/memory.max": "max", "/cg/cpu.max": "max 100000"}
    assert linux(monkeypatch, "0::/", V2, files) == slots.Readings(20 * GB, 10)


def test_mac_page_size_and_reclaimable_pages(monkeypatch):
    output = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                                10000.
Pages inactive:                              520.
Pages speculative:                           101.
Pages wired down:                         200000."""
    monkeypatch.setattr(slots.sys, "platform", "darwin")
    monkeypatch.setattr(slots.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(slots.subprocess, "check_output", lambda *a, **kw: output)
    assert slots.read_resources() == slots.Readings(10621 * 16384, 8)


def test_windows_reads_available_physical_bytes(monkeypatch):
    def query(pointer):
        record = pointer._obj
        assert record.dwLength == 64
        record.ullTotalPhys = 20 * GB
        record.ullAvailPhys = 8 * GB
        return 1

    monkeypatch.setattr(slots.sys, "platform", "win32")
    monkeypatch.setattr(slots.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(
        slots.ctypes,
        "windll",
        SimpleNamespace(kernel32=SimpleNamespace(GlobalMemoryStatusEx=query)),
        raising=False,
    )
    assert slots.read_resources() == slots.Readings(8 * GB, 8)


def test_empty_container_record_cannot_certify_the_host(monkeypatch):
    assert linux(monkeypatch, "", V2, {}).available_bytes is None


def test_hybrid_group_uses_controller_which_owns_each_resource(monkeypatch):
    mounts = V2 + "\n31 12 0:28 / /v1 rw - cgroup cgroup rw,memory"
    files = {
        "/v1/memory.limit_in_bytes": str(9 * GB),
        "/v1/memory.usage_in_bytes": str(4 * GB),
        "/cg/cpu.max": "400000 100000",
    }
    assert linux(monkeypatch, "0::/\n2:memory:/", mounts, files) == slots.Readings(
        5 * GB, 4
    )


def test_v2_real_root_without_limits_uses_child_limits(monkeypatch):
    mount = "30 12 0:28 / /cg ro - cgroup2 cgroup rw"
    files = {
        "/cg/job/memory.max": str(9 * GB),
        "/cg/job/memory.current": str(4 * GB),
        "/cg/job/cpu.max": "400000 100000",
        "/cg/cgroup.controllers": "cpu memory",
    }
    assert linux(monkeypatch, "0::/job", mount, files) == slots.Readings(5 * GB, 4)


def test_namespace_with_controller_listing_and_limits_must_use_limits(monkeypatch):
    files = {
        "/cg/cgroup.controllers": "cpu memory",
        "/cg/memory.max": str(9 * GB),
        "/cg/memory.current": str(6 * GB),
        "/cg/cpu.max": "200000 100000",
    }
    mounts = "30 12 0:28 / /cg ro - cgroup2 cgroup rw"
    assert linux(monkeypatch, "0::/", mounts, files) == slots.Readings(3 * GB, 2)


def test_unrepresented_project_can_claim_the_reserved_place():
    running = (slots.Running(GB, project="A"),)
    inputs = dict(running=running, waiting_projects=("A", "B", "C"))
    assert capacity(project="A", limit=2, **inputs).starts == 0
    assert capacity(project="B", limit=2, **inputs).starts == 1
    assert capacity(project="B", limit=2, memory=5, **inputs).starts == 0
    assert capacity(project="B", limit=3, **inputs).starts == 1


def test_unrepresented_waiter_keeps_place_when_another_project_already_runs():
    running = (slots.Running(GB, project="A"), slots.Running(GB, project="C"))
    inputs = dict(limit=3, running=running, waiting_projects=("B",))
    assert capacity(project="A", **inputs).starts == 0
    assert capacity(project="B", **inputs).starts == 1
    assert capacity(project="C", **inputs).starts == 0


@pytest.mark.parametrize("limit,remaining", [(3, 1), (4, 2)])
def test_waiter_already_running_does_not_keep_a_place(limit, remaining):
    running = (slots.Running(GB, project="A"), slots.Running(GB, project="B"))
    decision = capacity(
        project="A", limit=limit, running=running, waiting_projects=("B",)
    )
    assert decision.starts == remaining
    assert "place kept" not in decision.reason


def test_only_candidate_waiting_does_not_keep_a_place_for_itself():
    running = (slots.Running(GB, project="A"),)
    assert (
        capacity(project="B", limit=3, running=running, waiting_projects=("B",)).starts
        == 2
    )


def test_unknown_waiter_or_owner_does_not_release_the_reserved_place():
    joined = (slots.Running(GB, project="A"), slots.Running(GB, project="C"))
    ambiguous = (slots.Running(GB), slots.Running(GB, project="C"))
    assert (
        capacity(project="A", limit=3, running=joined, waiting_projects=(None,)).starts
        == 0
    )
    assert (
        capacity(
            project="A", limit=3, running=ambiguous, waiting_projects=("B",)
        ).starts
        == 0
    )
    assert capacity(limit=3, running=joined, waiting_projects=("B",)).starts == 0


def test_negative_container_usage_is_not_free_memory(monkeypatch):
    files = {
        "/cg/memory.max": str(10 * GB),
        "/cg/memory.current": "-1",
        "/cg/memory.stat": "inactive_file 0",
        "/cg/cpu.max": "max 100000",
    }
    assert linux(monkeypatch, "0::/", V2, files).available_bytes is None


@pytest.mark.parametrize("missing", ["cpu", "memory"])
def test_v2_missing_controller_still_checks_parent(monkeypatch, missing):
    enabled = "memory" if missing == "cpu" else "cpu"
    files = {
        "/cg/memory.max": str(10 * GB),
        "/cg/memory.current": str(3 * GB),
        "/cg/cpu.max": "400000 100000",
        "/cg/job/cgroup.controllers": f"{enabled} pids",
        "/cg/job/memory.max": "max",
        "/cg/job/cpu.max": "max 100000",
    }
    del files[f"/cg/job/{missing}.max"]
    assert linux(monkeypatch, "0::/tenant/job", V2, files) == slots.Readings(7 * GB, 4)
    files["/cg/job/cgroup.controllers"] = "cpu memory"
    assert linux(monkeypatch, "0::/tenant/job", V2, files) == slots.Readings(None, None)


def test_v1_only_hierarchy_root_can_omit_cpu_quota(monkeypatch):
    mount = "31 12 0:28 / /cpu rw - cgroup cgroup rw,cpu"
    files = {
        "/cpu/job/cpu.cfs_quota_us": "300000",
        "/cpu/job/cpu.cfs_period_us": "100000",
    }
    assert linux(monkeypatch, "3:cpu:/job", mount, files) == slots.Readings(20 * GB, 3)
    assert linux(monkeypatch, "3:cpu:/job", mount, {}) == slots.Readings(None, None)
    private = mount.replace(" / /cpu", " /tenant /cpu")
    assert linux(monkeypatch, "3:cpu:/", private, {}) == slots.Readings(None, None)


def test_memory_reason_rounds_only_the_display():
    result = slots.run_slots(
        slots.Readings(6_269_120_000, 10), limit=8, template_peak_bytes=GB
    )
    assert "6.3 GB available" in result.reason
    assert result.starts == 2


def test_partial_v1_quota_pair_is_not_a_hierarchy_root(monkeypatch):
    mount = "31 12 0:28 / /cpu rw - cgroup cgroup rw,cpu"
    files = {"/cpu/cpu.cfs_period_us": "100000"}
    assert linux(monkeypatch, "3:cpu:/", mount, files) == slots.Readings(None, None)


def test_small_peak_is_not_reported_as_zero():
    assert "under 0.1 GB each" in capacity(template_peak_bytes=40_000_000).reason

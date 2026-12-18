# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
GC-01f: a PSS/E pack with series capacitors that the fault levels short.

Our fault solvers short an in-service capacitor whose protection is not
``none`` (IEC 60909-0 neglects a series capacitor with a voltage-limiting
device in parallel), while the RAW writes it in with its bypass open (the
steady-state case). The pack lists each such capacitor's bypass branch in its
README and manifest, and every fault script closes those bypasses at the
fault and reopens them once it is cleared.

The campus: PCC=1, MV1=2, MV2=3, MV1C=4. CB1 runs MV1C -> MV2 ('1'); SC1 and
SC3 (bypassed) MV1 -> MV1C are '1' and '2', SC2 (protection none) MV1C -> MV2
is '2'; the bypasses then take SC1 '3', SC2 '3' (on 4-3), SC3 '4'.
"""

import ast
import copy
import json

import pandapower as pp
import pytest

from gridspine.handoff import psse_pack as PP
from gridspine.handoff.dyr_writer import PocBranch
from gridspine.handoff.raw_writer import fault_bypasses
from gridspine.ingest.campus import build_campus
from gridspine.ingest.psse_raw_parse import read_raw
from gridspine.static import series_caps as SC
from tests.gridspine.test_campus import t
from tests.gridspine.test_island_flow import spec
from tests.gridspine.test_psse_pack import _write

PLANT = PP.Plant("PV1", PocBranch("trafo", 0, 0))

#: Hand-written: SC1 and SC3, never SC2 (protection none), on their bypass CKT.
LISTED = [
    {"capacitor": "SC1", "i": 2, "j": 4, "bypass_ckt": "3"},
    {"capacitor": "SC3", "i": 2, "j": 4, "bypass_ckt": "4"},
]


def _spec(protections=("bypassed", "none", "bypassed")):
    """``spec()`` with MV1 -> SC1 -> MV1C -> CB1 -> MV2, SC2 beside CB1, SC3 beside SC1."""
    s = spec()
    c = s["campus"]
    c["buses"]["MV1C"] = {"vn_kv": 20.0}
    c["cables"]["CB1"]["from_bus"] = "MV1C"
    pairs = {"SC1": ("MV1", "MV1C"), "SC2": ("MV1C", "MV2"), "SC3": ("MV1", "MV1C")}
    c["series_capacitors"] = {
        name: {
            "from_bus": a,
            "to_bus": b,
            "xc_ohm": t(0.1, "datasheet"),
            "protection": prot,
        }
        for (name, (a, b)), prot in zip(pairs.items(), protections)
    }
    return s


def _readme_lines(out):
    return [
        ln
        for ln in (out / "README.md").read_text().splitlines()
        if "bypass branch" in ln
    ]


# --- A4-1: the README and manifest list ---------------------------------------


def test_fault_bypasses_are_the_caps_the_fault_levels_short_on_their_bypass_ckt():
    net = build_campus(_spec()).net
    assert fault_bypasses(net) == [("SC1", 2, 4, "3"), ("SC3", 2, 4, "4")]
    # a closed switch across MV1-MV1C, both caps in service: already bypassed
    joined = copy.deepcopy(net)
    pp.create_switch(joined, 1, 3, et="b", closed=True)
    assert fault_bypasses(joined) == []
    # out of service (open in our fault levels too) or already bypassed by a
    # closed switch (the RAW writes the bypass closed): nothing to close
    net.impedance.at[0, "in_service"] = False
    assert fault_bypasses(net) == [("SC3", 2, 4, "4")]
    SC.bypass(net, 2)
    assert fault_bypasses(net) == []


def test_the_pack_lists_each_bypassed_cap_in_its_readme_and_manifest(tmp_path):
    _hc, m, out = _write(tmp_path, _spec())
    assert m["fault_bypasses"] == LISTED
    assert json.loads((out / "manifest.json").read_text())["fault_bypasses"] == LISTED
    # the same circuits as the pack's own .raw writes each capacitor's bypass, open
    (raw,) = [f for f in m["files"] if f.endswith(".raw")]
    br = read_raw(out / raw).tables["branch"]
    written = {
        str(r.NAME).strip(): (int(r.I), int(r.J), str(r.CKT).strip(), int(r.ST))
        for r in br.itertuples()
    }
    assert [written[f"{b['capacitor']}~bypass"] for b in LISTED] == [
        (b["i"], b["j"], b["bypass_ckt"], 0) for b in LISTED
    ]
    assert _readme_lines(out) == [
        f"- {cap}: bypass branch 2-4 circuit '{ckt}'. Our fault levels short this "
        "capacitor (IEC 60909-0 neglects a series capacitor with a voltage-limiting "
        "device in parallel); the RAW and .seq keep it in, bypass open, as in steady "
        "state. A PSS/E fault run should close this bypass branch."
        for cap, ckt in (("SC1", "3"), ("SC3", "4"))
    ]


@pytest.mark.parametrize("which", ["no capacitor", "protection none only"])
def test_a_pack_with_nothing_to_bypass_has_no_list(tmp_path, which):
    s = spec() if which == "no capacitor" else _spec(("none", "none", "none"))
    _hc, m, out = _write(tmp_path, s, plant=PLANT)
    assert "fault_bypasses" not in m
    assert "fault_bypasses" not in (out / "manifest.json").read_text()
    assert _readme_lines(out) == []
    assert "bypass" not in (out / "README.md").read_text().lower()
    for script in out.glob("run_*.py"):
        assert "FAULT_BYPASSES" not in script.read_text()


# --- A4-2: each fault script closes them for the fault, run on a fake psspy ---


class _Psspy:
    """Records every psspy call; ``sysmva`` returns 100.0, any other (0, 0.0)."""

    def __init__(self, log):
        self.log = log

    def __getattr__(self, name):
        def call(*args):
            self.log.append((name, *args))
            return 100.0 if name == "sysmva" else (0, 0.0)

        return call


def _event_calls(text):
    """
    The psspy calls (and runs) the script's own top-level statements make
    from the run to T_EVENT through the run to T_END, executed against a
    fake psspy, with its literal constants bound.
    """
    body = ast.parse(text).body
    consts = []
    for n in body:
        if isinstance(n, ast.Assign):
            try:
                ast.literal_eval(n.value)
            except ValueError:
                continue
            consts.append(n)
    src = [ast.unparse(n) for n in body]
    start = next(k for k, s in enumerate(src) if "T_EVENT)" in s and "run" in s)
    stop = next(k for k, s in enumerate(src) if "T_END)" in s and "run" in s)
    log = []
    ns = {
        "psspy": _Psspy(log),
        "_run": lambda t_stop: log.append(("run", t_stop)),
    }
    exec(compile(ast.Module(consts, []), "consts", "exec"), ns)
    exec(compile(ast.Module(body[start : stop + 1], []), "events", "exec"), ns)
    return log, ns


def _scripts(tmp_path, s):
    _hc, m, out = _write(tmp_path, s, plant=PLANT)
    texts = {f: (out / f).read_text() for f in m["files"] if f.startswith("run_")}
    assert texts
    return texts


def test_every_fault_script_closes_the_bypasses_for_the_fault_and_reopens_them(
    tmp_path,
):
    seen = set()
    for name, text in _scripts(tmp_path, _spec()).items():
        log, ns = _event_calls(text)
        log = [c for c in log if c[0] != "sysmva"]  # the 1-phase Z_f base read
        kinds = [c[0] for c in log]
        fault = next(
            (k for k in ("dist_bus_fault", "dist_scmu_fault_2") if k in kinds), None
        )
        if fault is None:  # no fault: no bypass touched
            assert not {"dist_branch_close", "dist_branch_trip"} & set(kinds), name
            continue
        seen.add(fault)
        t_event = ns["T_EVENT"]
        f, c = kinds.index(fault), kinds.index("dist_clear_fault")
        # run to the fault, close both bypasses, fault, run, clear, reopen both, run on
        assert log[: f + 1] == [
            ("run", t_event),
            ("dist_branch_close", 2, 4, "3"),
            ("dist_branch_close", 2, 4, "4"),
            log[f],
        ], name
        assert log[c:] == [
            ("dist_clear_fault", 1),
            ("dist_branch_trip", 2, 4, "3"),
            ("dist_branch_trip", 2, 4, "4"),
            ("run", ns["T_END"]),
        ], name
    assert seen == {"dist_bus_fault", "dist_scmu_fault_2"}


def test_without_bypassed_caps_a_fault_script_touches_no_branch(tmp_path):
    for name, text in _scripts(tmp_path, _spec(("none", "none", "none"))).items():
        log, _ns = _event_calls(text)
        assert not {"dist_branch_close", "dist_branch_trip"} & {c[0] for c in log}, name


@pytest.mark.parametrize(
    "entry",
    [(2, 4), (2, 4, 3), (0, 4, "3"), (2, "4", "3"), (2, 4, "3", "x")],
)
def test_a_malformed_fault_bypass_is_refused(tmp_path, entry):
    from gridspine.handoff.psspy_scripts import write_scripts
    from gridspine.schema.contracts import ContractError
    from tests.gridspine.test_psspy_scripts import KW, _battery

    with pytest.raises(
        ContractError, match=r"fault_bypasses entry .* \(bus, bus, ckt\)"
    ):
        write_scripts(_battery(), str(tmp_path), **KW, fault_bypasses=[entry])
    assert list(tmp_path.iterdir()) == []

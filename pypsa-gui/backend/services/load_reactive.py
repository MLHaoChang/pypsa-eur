# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The reactive demand the project's own AC power flow gives its loads (LOAD-PF-2, engine check E2-14).

The rule is gridspine's (``ingest.load_pf.load_mvar``), the campus study's too, so that two load flows of one project
rest on the same loads. This module finds what the rule needs in the project's folder, puts the numbers on the network
for the length of one flow, and tells whether the campus file's power factors changed since. Nothing is stored in the
network."""

import contextlib
import functools
import json
import logging
import math
import weakref
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from services.results import stored_flow

try:
    from gridspine.ingest import load_pf as gl
    from gridspine.schema.refusal import load_yaml
except (
    ImportError
):  # a build without gridspine keeps PyPSA's own reading, and says so (`NO_RULE`)
    gl = None

logger = logging.getLogger(__name__)

#: The result state's keys: the table with its notes, and the campus file's power factors the flow ran with.
RESULT_KEY, CAMPUS_KEY = "ac_pf_load_mvar", "ac_pf_campus_pf"
#: ``component`` of a row that is a Link which draws power; a load's row has none.
LINK = "Link"
#: `campus_electrical_service`'s SUBDIR and CAMPUS_FILE; that module is too heavy to import for a solve's input hash.
CAMPUS_PATH = ("campus_electrical", "campus_input.yaml")
#: So many loads a sentence names.
NAMED = 5
NO_RULE = "this build has no rule for loads without reactive power, so they count as power factor 1"


def defaults() -> dict:
    """The power factors assumed for a load nobody gave one: of an IT load, and of any other."""
    return {} if gl is None else {"it": gl.IT_LOAD_PF, "other": gl.LOAD_PF}


def _folder(ctx) -> Path | None:
    d = getattr(ctx, "storage_dir", None)
    return Path(d) if d else None


@functools.lru_cache(maxsize=32)
def _read_campus(path: str, _mtime: int, _size: int) -> pd.DataFrame:
    """One version of a campus file is read once: the staleness check below is polled. The caller changes nothing."""
    return gl.campus_load_pf(load_yaml(Path(path).read_bytes()))


def _campus(folder: Path | None, n) -> tuple[pd.DataFrame | None, list[str]]:
    """What of the campus file counts for the loads and Links of ``n``, None without a file, and the names whose number
    in it does not, because a load and a Link share them (`gl.campus_pf_of`). A file that cannot be read raises."""
    path = folder.joinpath(*CAMPUS_PATH) if folder else None
    if path is None or not path.is_file():
        return None, []
    st = path.stat()
    campus = _read_campus(str(path), st.st_mtime_ns, st.st_size)
    return (campus, []) if n is None else gl.campus_pf_of(n, campus)


def _shared_line(names: list[str]) -> str:
    """That the numbers typed in the campus file for ``names`` are not used, and what to do. No full stop."""
    one = len(names) == 1
    return (
        f"the campus file's power factor{'' if one else 's'} for {_named([f'“{x}”' for x in names])} "
        f"{'is' if one else 'are'} not used, because a load and a link have "
        f"{'that name. Rename' if one else 'each of these names. For each name, rename'} one of the two in the project, "
        "and give its unit in the campus file the same new name"
    )


def campus_changed(ctx, state: dict) -> list[str]:
    """The loads for which a run now would take another power factor from the campus file than the load flow in
    ``state`` did. A load that takes the project's own number is not among them: the file does not move its result."""
    recorded = stored_flow.campus_pf(state.get(CAMPUS_KEY))
    table = stored_flow.load_table(state.get(RESULT_KEY))
    n = getattr(ctx, "network", None)
    if gl is None or recorded is None or table is None:
        return []
    rows = [r for r in table["rows"] if r["source"] in (gl.CAMPUS_FILE, gl.DEFAULT)]
    try:
        campus, _ = _campus(_folder(ctx), n)
        now = {} if campus is None else campus["pf"].to_dict()
    except Exception:  # noqa: BLE001 - any unreadable file is one state: it may hold a number for any of them
        return (
            list(dict.fromkeys(r["load"] for r in rows)) if recorded["readable"] else []
        )
    # a load that ``without`` does not name reads as changed
    without = recorded["without"]

    def factor(r):
        given_none = gl.LOAD_PF if _is_link(r) else without.get(r["load"])
        return now.get(r["load"], given_none)

    changed = (
        r["load"]
        for r in rows
        if (at := factor(r)) is None or abs(at - r["pf"]) > gl.PF_SAME
    )
    return list(dict.fromkeys(changed))  # a load and a Link can share a name


def _is_link(row: dict) -> bool:
    return row.get("component") == LINK


def _link_rows(table: pd.DataFrame) -> list[dict]:
    """The rows of `gl.link_mvar` as a result keeps them."""
    return [
        {**r, "component": LINK} for r in json.loads(table.to_json(orient="records"))
    ]


#: id of a network -> (the network, its edit counter, `counted_at_one`'s answer then). A Network has no hash.
_AT_ONE: dict[int, tuple] = {}


def counted_at_one(ctx, state: dict) -> list[str]:
    """The loads and Links an older flow took at power factor 1 for want of a number: the loads before LOAD-PF-2 (no
    table in ``state``, or none that can be read), the Links before a table held them."""
    table = stored_flow.load_table(state.get(RESULT_KEY))
    n = getattr(ctx, "network", None)
    if gl is None or n is None or state.get("ac_pf_results") is None:
        return []
    if table is not None and table["links_counted"]:
        return []
    loads, links = _without_a_number(ctx, n)
    return links if table is not None else [*loads, *links]


def _without_a_number(ctx, n) -> tuple[list[str], list[str]]:
    """The loads and the Links that draw power and get none of it from the project. Polled, so worked out once per
    edit of the network."""
    edit = getattr(ctx, "network_revision", None)
    known = _AT_ONE.get(id(n))
    if edit is not None and known and known[0]() is n and known[1] == edit:
        return known[2]
    q, table = gl.load_mvar(n, imported=_imported(_folder(ctx)))
    open_ = table.loc[table["source"].isin((gl.CAMPUS_FILE, gl.DEFAULT)), "load"]
    # a load that never draws took nothing
    found = (
        [name for name in open_ if q[name].any()],
        list(gl.link_mvar(n)[1]["load"]),
    )
    if edit is not None:
        _AT_ONE[id(n)] = (
            weakref.ref(n, lambda _, key=id(n): _AT_ONE.pop(key, None)),
            edit,
            found,
        )
    return found


def assumed_line(state: dict) -> str | None:
    """The line that goes with any figure of the load flow in ``state``: how many loads and Links rest on an assumed
    power factor, and how many Links an older one counted at 1. None when neither."""
    table = stored_flow.load_table(state.get(RESULT_KEY))
    if table is None:
        return None
    rows, links = table["rows"], len(table["links"])
    assumed = sum(1 for r in rows if gl is not None and r["source"] == gl.DEFAULT)
    said = []
    if assumed:
        said.append(f"Assumes a power factor for {assumed} of {_counted(rows)}.")
    if links:
        draw = "link that draws" if links == 1 else "links that draw"
        said.append(f"Counts {links} {draw} power at power factor 1.")
    return " ".join(said) or None


def outdated(ctx, state: dict) -> str | None:
    """Why the load flow in ``state`` no longer holds for its loads' reactive demand, in the user's words, or None."""
    if campus_changed(ctx, state):
        return "a load's power factor in the campus file changed after the AC power flow: re-run it"
    if counted_at_one(ctx, state):
        older = stored_flow.load_table(state.get(RESULT_KEY)) is None
        what = "loads without reactive demand" if older else "links that draw power"
        return f"the AC power flow counted {what} at power factor 1: re-run it"
    return None


def _counted(rows: list[dict]) -> str:
    """How many loads the rows are, and the links with them: "6 loads and links that draw power"."""
    if any(_is_link(r) for r in rows):
        return (
            f"{len(rows)} load{'' if len(rows) == 1 else 's'} and links that draw power"
        )
    return f"{len(rows)} load{'' if len(rows) == 1 else 's'}"


def _one_load(n, name: str):
    """What `gl.load_mvar` reads of ``n``, of the one load: a card never waits for the hours of all the others."""
    return SimpleNamespace(
        loads=n.loads.loc[[name]],
        buses=n.buses,
        snapshots=n.snapshots,
        get_switchable_as_dense=lambda component, attr: n.get_switchable_as_dense(
            component, attr, inds=pd.Index([name])
        ),
    )


def without_card(ctx, name: str | None = None) -> list[dict]:
    """For the field "Power factor of this load": per load on an AC bus (or of ``name`` alone), what counts while it
    is empty. ``source`` and
    ``pf`` are `gl.load_mvar`'s without any typed on a load; ``series``: its Mvar come hour by hour; ``file_zero``: its
    0 Mvar come from a grid file, which the field counts before (LOAD-PF-4)."""
    n = getattr(ctx, "network", None)
    if gl is None or n is None or n.loads.empty:
        return []
    folder = _folder(ctx)
    try:
        campus, _ = _campus(folder, n)
    except Exception:  # noqa: BLE001 - the flow itself says that the file could not be read
        logger.warning("campus file not read for the load field", exc_info=True)
        campus = None
    q, table = gl.load_mvar(
        n if name is None else _one_load(n, name),
        _kinds(folder, n),
        campus,
        _imported(folder),
        card=False,
    )
    rows = json.loads(table[["load", "source", "pf"]].to_json(orient="records"))
    for r in rows:
        r["series"] = r["load"] in n.loads_t["q_set"]
        r["file_zero"] = r["source"] == gl.STATED and not q[r["load"]].any()
    return rows


def card_basis(ctx, name: str) -> dict | None:
    """What the field "Power factor of this load" says below it for load ``name``: its row of `without_card`, or with
    ``unused`` why no study reads a number typed there ("switched off", "not on an AC bus"). None: not known."""
    if gl is None or (n := getattr(ctx, "network", None)) is None:
        return None
    if rows := without_card(ctx, name):
        return rows[0]
    off = not n.loads.at[name, "active"]
    return {"load": name, "unused": "switched off" if off else "not on an AC bus"}


def _imported(folder: Path | None) -> list[str]:
    """The loads a PowerFactory import named in ``metadata.json``: their 0 Mvar came from the file."""
    try:
        names = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))[
            "import"
        ]["names"]
        return [str(x["name"]) for x in names if x.get("component") == "Load"]
    except (OSError, ValueError, RecursionError, KeyError, TypeError, AttributeError):
        return []


def _kinds(folder: Path | None, n) -> dict:
    from services import site_facts
    from services.template_marker import read_marker

    try:
        return site_facts.kinds_by_name(read_marker(folder), n) if folder else {}
    except Exception:  # noqa: BLE001 - a kind that cannot be read is no kind: the common default, tagged assumed
        logger.warning("load kinds not read for the load flow", exc_info=True)
        return {}


@contextlib.contextmanager
def applied(n, ctx, phase):
    """``n`` with every AC load's Mvar on it, for one flow under the caller's lock; ``n`` as it was afterwards. Yields
    the two result keys, and the Mvar that Links draw in the optimised dispatch, a column per bus: PyPSA has no place
    for them on a Link, so `pf_parts.solve` puts them on the copy it solves."""
    if gl is None:
        phase(f"Stage 2: {NO_RULE}.")
        yield (
            {
                RESULT_KEY: {
                    "rows": [],
                    "error": NO_RULE,
                    "campus_file": False,
                    "links": [],
                },
                CAMPUS_KEY: None,
            },
            None,
        )
        return
    folder, error, shared = _folder(ctx), None, []
    try:
        campus, shared = _campus(folder, n)
    except Exception as exc:  # noqa: BLE001 - said beside the result, never silently the default
        logger.warning("campus file not read for the load flow", exc_info=True)
        campus, error = (
            None,
            f"the campus file could not be read ({type(exc).__name__})",
        )
        phase(
            f"Stage 2: {error[0].upper()}{error[1:]}; its power factors are not used."
        )
    if shared:
        phase(f"Stage 2: {_shared_line(shared)}.")
    gl.refuse_unusable_demand(n)
    kinds = _kinds(folder, n)
    q, table = gl.load_mvar(n, kinds, campus, _imported(folder))
    # each load's power factor were the campus file to say nothing of it: what `campus_changed` compares with
    without = {name: gl.default_load_pf(kinds.get(name)) for name in table["load"]}
    drawn, link_table = gl.link_mvar(n, campus)
    rows = [*json.loads(table.to_json(orient="records")), *_link_rows(link_table)]
    assumed = sum(1 for r in rows if r["source"] == gl.DEFAULT)
    if assumed:
        phase(
            f"Stage 2: {assumed} of {_counted(rows)} {'has' if assumed == 1 else 'have'} no reactive power in the project; "
            f"{'its' if assumed == 1 else 'their'} power factor is assumed."
        )
    before = n.loads_t["q_set"]
    try:
        n.loads_t["q_set"] = pd.concat(
            [before.drop(columns=q.columns, errors="ignore"), q], axis=1
        )
        yield (
            {
                RESULT_KEY: {
                    "rows": rows,
                    "error": error,
                    "campus_file": campus is not None,
                    "links": [],
                    "links_counted": True,
                    "shared_names": shared,
                },
                CAMPUS_KEY: {"readable": error is None, "without": without},
            },
            drawn,
        )
    finally:
        n.loads_t["q_set"] = before


# ── the converter sizing of a solve (`solver.pcs_statcom`) ───────────────────


def mark_imported(n, project_dir) -> None:
    """Write the proof of `_imported` into ``n``, a private copy whose solve will not see ``metadata.json``."""
    names = n.loads.index.intersection(
        _imported(Path(project_dir) if project_dir else None)
    )
    if gl is None or names.empty:
        return
    column = (
        n.loads[gl.Q_SET_SOURCE]
        if gl.Q_SET_SOURCE in n.loads
        else pd.Series("", n.loads.index)
    )
    n.loads[gl.Q_SET_SOURCE] = column.where(~n.loads.index.isin(names), gl.FROM_FILE)


def grown_q_set(n, factors) -> pd.DataFrame:
    """``loads_t.q_set`` with the Mvar the project states grown as the MW are (``factors``: `load_scale_factors`), so
    that a load keeps its power factor. The sizing's rows read it; a new frame, ``n`` is not changed."""
    q = n.loads_t["q_set"]
    static = n.loads["q_set"]
    names = {col for _, col, *_ in factors if col in n.loads.index}
    fixed = [x for x in names if x not in q and static[x]]
    q = q.reindex(columns=[*q.columns, *fixed]).astype(float)
    q[fixed] = static[fixed].to_numpy(dtype=float)
    period = q.index.get_level_values(0)
    for at, col, _, factor in factors:
        if col in q:
            q.loc[period == at, col] *= factor
    return q


def grown_tags(n, config) -> list[list]:
    """The growth factors that `grown_q_set` applies to Mvar the project states, for the solve's fingerprint."""
    from services.adequacy.demand import load_scale_factors

    if isinstance(config, dict):
        config = SimpleNamespace(**config)
    q = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    has = set(q.columns[(q != 0.0).any()])
    return [
        [str(at), col, factor]
        for at, col, _, factor in load_scale_factors(n, config)
        if col in has
    ]


def _solve_folder() -> Path | None:
    from services.pypsa_service import PyPSAService

    return _folder(PyPSAService.solve_target_context())


def _buses_behind(n, link: str) -> set[str]:
    """`gl.buses_behind`, not walking into the grid through another connection the project marks (``eh_role``)."""
    from models.energy_hub import EH_IMPORT_ROLES

    role = n.links["eh_role"] if "eh_role" in n.links else pd.Series("", n.links.index)
    marked = (
        role.fillna("").astype(str).str.strip().isin([*EH_IMPORT_ROLES, "grid_export"])
    )
    return gl.buses_behind(n, link, n.links.index[marked])


def behind(n, link: str) -> tuple[pd.Series, list[dict], str | None]:
    """The Mvar per snapshot of the loads that ``link`` (bus0 grid, bus1 campus) feeds, on whichever AC bus behind it,
    their rows (``gl.MVAR_TABLE``) with those of the Links that can draw power there (`link_terms`), and what of the
    campus file was not used, in words, by the load flow's rule, for the project being solved."""
    if gl is not None:
        gl.refuse_unusable_demand(n)
    return _behind(n, link, _solve_folder())


def _behind(
    n, link: str, folder: Path | None
) -> tuple[pd.Series, list[dict], str | None]:
    buses = {n.links.at[link, "bus1"]} if gl is None else _buses_behind(n, link)
    names = n.loads.index[n.loads["bus"].isin(buses)]
    if gl is None:
        return (
            n.get_switchable_as_dense("Load", "q_set")[names].sum(axis=1),
            [],
            NO_RULE,
        )
    unread = None
    try:
        campus, shared = _campus(folder, n)
    except Exception as exc:  # noqa: BLE001 - said beside the result, never silently the default
        logger.warning("campus file not read for the converter sizing", exc_info=True)
        campus, shared = None, []
        unread = f"the campus file could not be read ({type(exc).__name__}), so its power factors were not used"
    q, table = gl.load_mvar(n, _kinds(folder, n), campus, _imported(folder))
    loads = table[table["load"].isin(names)]
    links = []
    for name in _drawing(n, buses):
        pf, source = gl.link_pf(name, campus)
        links.append({"load": name, "component": LINK, "source": source, "pf": pf})
    rows = [*json.loads(loads.to_json(orient="records")), *links]
    shared = [x for x in shared if any(r["load"] == x for r in rows)]
    return (
        q[list(loads["load"])].sum(axis=1),
        rows,
        unread or (_shared_line(shared) if shared else None),
    )


def _drawing(n, buses: set[str]) -> dict[str, list[tuple[str, pd.Series]]]:
    """`gl.drawing_links` at ``buses``."""
    out = {}
    for name, ports in gl.drawing_links(n).items():
        if here := [(bus, share) for bus, share in ports if bus in buses]:
            out[name] = here
    return out


def link_terms(n, link: str, rows: list[dict]) -> list[tuple[str, pd.Series]]:
    """What the Links in ``rows`` (`behind`) draw behind ``link``: the Link, and the Mvar per MW of its power by
    snapshot, once per port. Where that times its power is below 0 the Link delivers, and draws nothing."""
    pf = {r["load"]: r["pf"] for r in rows if _is_link(r)}
    if not pf:
        return []
    draws = _drawing(n, _buses_behind(n, link))
    return [
        (name, share * math.tan(math.acos(pf[name])))
        for name in pf
        for _, share in draws[name]
    ]


def links_drew(n, link: str, rows: list[dict]) -> pd.Series:
    """The Mvar per snapshot that the Links in ``rows`` drew behind ``link`` in the solved dispatch."""
    p0, total = n.links_t["p0"], pd.Series(0.0, n.snapshots)
    for name, per_mw in link_terms(n, link, rows):
        if name in p0:
            total += (per_mw * p0[name].fillna(0.0)).clip(lower=0.0)
    return total


def _named(items: list[str]) -> str:
    """The items as a sentence lists them, at most `NAMED` of them."""
    if len(items) > NAMED:
        items = [*items[:NAMED], f"{len(items) - NAMED} more"]
    return " and ".join([", ".join(items[:-1]), items[-1]] if items[1:] else items)


def sizing_note(n, link: str, rows: list[dict], error: str | None) -> str | None:
    """What a result of the converter sizing on ``link`` says of the reactive demand it was sized for: the assumed
    power factors in ``rows`` (`behind`), then all that makes the sizes too small, and what of the campus file was not
    used. It follows a colon and has no full stop. None when all of it is stated and counted."""
    if gl is None:
        return NO_RULE
    said = []
    open_ = [r for r in rows if r["source"] == gl.DEFAULT]
    if open_:
        each = _named([f"“{r['load']}” {round(r['pf'], 3):g}" for r in open_])
        said.append(
            f"the power factor of {len(open_)} of {_counted(rows)} behind the connection is assumed ({each})"
        )
    own, draws = n.links.at[link, "bus1"], _drawing(n, _buses_behind(n, link))

    def is_far(r):
        if _is_link(r):
            return any(bus != own for bus, _ in draws[r["load"]])
        return n.loads.at[r["load"], "bus"] != own

    if far := [f"“{r['load']}”" for r in rows if is_far(r)]:
        said.append(
            f"the reactive power of the transformers and cables between the connection and {_named(far)} is not "
            "counted, so the converters and the STATCOM can be too small"
        )
    if error:
        said.append(error)
    said[1:] = [f"{x[0].upper()}{x[1:]}" for x in said[1:]]
    return ". ".join(said) or None


def solve_tags(n, link: str, folder: Path | None) -> list[list]:
    """What the solve's input fingerprint must hold besides the network: the power factors that do not come from it,
    the loads the sizing did not count before LOAD-PF-2 because they stand on another bus than ``link``'s own, and the
    Links that draw power, which it counted at power factor 1."""
    if gl is None:
        return []
    own = n.links.at[link, "bus1"]
    try:
        rows = _behind(n, link, folder)[1]
    except Exception:  # noqa: BLE001 - a fingerprint is read all the time; the solve itself says what is wrong
        logger.warning("loads not read for the solve's fingerprint", exc_info=True)
        return [["unreadable"]]
    return [
        [r["load"], r["pf"], LINK] if _is_link(r) else [r["load"], r["pf"]]
        for r in rows
        if r["source"] != gl.STATED or n.loads.at[r["load"], "bus"] != own
    ]

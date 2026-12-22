"""The read-back stage as the backend sees it (increment 6, spec stage 6).

Three functions over a study's run directory, keyed by the bundle HOUR the
engineer worked on: ingest an upload, report what has been read back, and
hand out one comparison as data. The backend imports only `gridspine.drivers`;
the comparison itself lives in `readback/results.py`.
"""
import math
from pathlib import Path

from gridspine.drivers.status import _bundles
from gridspine.readback.results import read_back, readback_figure, readback_summary
from gridspine.schema.contracts import ContractError


def _bundle_for(run_dir, hour: int) -> Path:
    bundles = _bundles(Path(run_dir))
    if int(hour) not in bundles:
        raise ContractError(
            f"no handoff bundle for hour {int(hour)}; bundles exist for {sorted(bundles)}"
        )
    return bundles[int(hour)]


def ingest_powerfactory_results(run_dir, hour: int, bus_csv, branch_csv=None) -> dict:
    """Compare the uploaded PowerFactory export with hour `hour`'s bundle and
    record the result in that bundle. Returns the summary."""
    return read_back(_bundle_for(run_dir, hour), bus_csv, branch_csv)


def readback_status(run_dir) -> dict:
    """{hour: summary} for every bundle that has a read-back."""
    out = {}
    for hour, bundle in _bundles(Path(run_dir)).items():
        summary = readback_summary(bundle)
        if summary is not None:
            out[hour] = summary
    return out


def result_figure(run_dir, hour: int, name: str) -> dict:
    return readback_figure(_bundle_for(run_dir, hour), name)


#: Where a pack judgment lands in the run directory (GC-07 part 5).
COMPLIANCE_DIR = "compliance"
JUDGMENT_JSON = "judgment.json"
JUDGMENT_CSV = "judgment.csv"
JUDGMENT_COLUMNS = (
    "case_id", "kind", "case_status", "check", "role", "status", "measured", "limit",
    "margin", "at_s", "unit", "quantity", "clause", "source", "detail", "data_hash",
    "contract_version",
)
#: Where the rated active power comes from when the caller gives none.
RATED_MW_SOURCE = "connection capacity p_connection_mw (campus file)"


#: Unit kinds whose power a site can deliver to the grid. A UPS only carries its own load.
_DELIVERING_KINDS = ("bess", "pv", "wind", "fuel_cell", "genset")


#: What gives a pack a rated power of its own (``ingest.campus``: the plant's unit and transformer).
_NAME_THE_PLANT = ("Name the plant's unit and its transformer under pcc.plant in the campus file, run the study "
                   "again, then run the EMT cases of the new pack.")
NO_CAPACITY = ("No rated power for the plant, and the campus file states no connection capacity, so the results "
               f"cannot be put in per unit. {_NAME_THE_PLANT}")
#: A pack from before packs carried the named plant's ratings (GC-28).
PACK_WITHOUT_RATINGS = ("No rated power for the plant. The campus file names the plant, but this pack was written "
                        "without its ratings. Run the study again, then run the EMT cases of the new pack.")


def _capacity_not_rated(campus: dict, capacity: float) -> str:
    """
    Why the connection capacity cannot be the rated power of the generating
    site, or "". It can be only without loads, on a connection in normal use,
    and up to the installed power: below that it is the agreed maximum.
    """
    units = (campus.get("units") or {}).values()
    installed = math.fsum(u["p_mw"]["value"] for u in units if u["kind"] in _DELIVERING_KINDS)
    causes = []
    if any(u["kind"] == "load" for u in units):
        causes.append("the site has loads")
    if campus["pcc"].get("tie_normally_open"):
        causes.append("the connection to the grid is normally open")
    if capacity > installed and not math.isclose(capacity, installed):
        causes.append("it is above the installed power of the generating units and "
                      f"batteries ({installed:g} MW)")
    if not causes:
        return ""
    named = " and ".join(filter(None, (", ".join(causes[:-1]), causes[-1])))
    return (f"No rated power for the plant. The connection capacity ({capacity:g} MW) is not used as its "
            f"rating, because {named}. {_NAME_THE_PLANT}")


def run_ratings(run_dir, rated_mva=None, mva_source="", rated_mw=None, mw_source=""):
    """
    The plant ratings for a pack judgment.

    ``rated_mw`` is the one given with its source, else the run's connection
    capacity (``campus.pcc.p_connection_mw``, named with the source the file
    states), but only where that can be the rating of the generating site
    (:func:`_capacity_not_rated`), and never when the file names the plant
    (``pcc.plant``), whose rating it states. Where it cannot, there is no rated
    power and ``mw_missing`` says why. ``rated_mva`` only when given with its source.
    """
    import yaml

    from gridspine.drivers.campus_study import CAMPUS_YAML
    from gridspine.readback.pack import Ratings

    missing = ""
    if rated_mw is None:
        path = Path(run_dir) / CAMPUS_YAML
        if path.is_file():
            campus = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("campus") or {}
            pcc = campus.get("pcc") or {}
            capacity = pcc.get("p_connection_mw")
            if pcc.get("plant"):
                missing = PACK_WITHOUT_RATINGS
            elif capacity is None:
                missing = NO_CAPACITY
            else:
                missing = _capacity_not_rated(campus, capacity["value"])
                if not missing:
                    rated_mw = capacity["value"]
                    mw_source = f"{RATED_MW_SOURCE}, source: {capacity['source']}"
    return Ratings(rated_mw, mw_source, rated_mva, mva_source, missing)


def run_data_hash(run_dir) -> str:
    """
    The campus data hash of a prepared run (GC-13): ``schema.model_set.model_hash``
    of its stored campus description, the value a pack built from this run
    carries as ``campus_data_hash``.
    """
    import yaml

    from gridspine.drivers.campus_study import CAMPUS_YAML
    from gridspine.schema.model_set import model_hash

    path = Path(run_dir) / CAMPUS_YAML
    try:
        spec = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(spec, dict):
            raise ContractError(f"{CAMPUS_YAML} is not a mapping")
        return model_hash(spec)
    except (ContractError, OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ContractError(f"{run_dir}: cannot read this run's campus ({exc})") from exc


def judge_pack_results(run_dir, pack_dir, profile: dict, ratings=None) -> dict:
    """
    Judge a pack's results (``readback.pack.judge_pack``) into the run directory.

    A pack written with ratings (GC-13) is judged on them and only for the
    run it was built from: one whose ``campus_data_hash`` is not this run's
    (``run_data_hash``) is refused, naming both, and nothing is written.
    Its ratings must be the run's declared plant ratings (GC-28,
    ``test_battery.check_plant_ratings``), or it is refused naming both;
    the header's ``plant_ratings`` says whether they matched a declared
    plant or were not checked because the campus declares none.

    Writes ``<run_dir>/compliance/judgment.json`` and ``judgment.csv``, each
    atomically; a re-run replaces both. Returns the judgment.
    """
    import csv
    import io
    import json

    from gridspine.drivers.campus_study import _write_text_atomic
    from gridspine.readback.pack import judge_pack, pack_ratings, read_manifest

    own = pack_ratings(pack_dir, read_manifest(pack_dir))
    if own is not None:
        run_hash = run_data_hash(run_dir)
        if own.campus_data_hash != run_hash:
            raise ContractError(
                f"pack {pack_dir} was built from campus data {own.campus_data_hash}, "
                f"not this run's {run_hash} ({run_dir}): a pack is never judged on "
                "another run's ratings"
            )
        from gridspine.drivers.campus_study import CAMPUS_YAML
        from gridspine.handoff.test_battery import check_plant_ratings
        from gridspine.ingest.campus import load_campus

        try:
            campus = load_campus(Path(run_dir) / CAMPUS_YAML)
        except (ContractError, KeyError, IndexError, ValueError, TypeError, AttributeError) as exc:
            raise ContractError(
                "This run's campus description no longer builds, so the pack's ratings "
                "cannot be checked against its plant. Run the campus study again."
            ) from exc
        plant = check_plant_ratings(own, campus)
    judgment = judge_pack(pack_dir, profile, ratings)
    if own is not None:
        judgment["header"]["plant_ratings"] = (
            f"match campus plant {plant}"
            if plant is not None
            else "not checked: this campus does not declare its plant"
        )
    out = Path(run_dir) / COMPLIANCE_DIR
    out.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, JUDGMENT_COLUMNS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for case in judgment["cases"]:
        base = {
            "case_id": case["case_id"],
            "kind": case["kind"],
            "case_status": case["status"],
            "data_hash": case["data_hash"],
            "contract_version": case["contract_version"],
        }
        if not case["rows"]:
            w.writerow({**base, "status": case["status"], "detail": case["detail"]})
        for row in case["rows"]:
            w.writerow({**row, **base})
    _write_text_atomic(out / JUDGMENT_CSV, buf.getvalue())
    _write_text_atomic(
        out / JUDGMENT_JSON, json.dumps(judgment, indent=1, sort_keys=True, allow_nan=False) + "\n"
    )
    return judgment

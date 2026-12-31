"""
Refuse to ship a bundle containing anything secret.

Run against a PyInstaller output tree BEFORE it is signed, notarised, zipped or
handed to anyone:

    python pypsa-gui/backend/smoke/check_bundle.py dist/PyPSA\\ GUI.app

Exit 0 = clean. Exit 1 = do not distribute this build.

**Why this is a hard gate and not a review checklist.** Every other packaging
mistake is a broken build you fix and rebuild. This one is a published API key:
`pypsa-gui/backend/.env` carries a real `ANTHROPIC_API_KEY` and the `SECRET_KEY`
that signs session cookies, and once a build is distributed there is no recall.
A `SECRET_KEY` identical across every install is the same class of problem.

The bait is that the obvious `.spec` line is a directory sweep —
`datas=[('pypsa-gui/backend', '.')]` — which picks all of this up in one go and
looks tidy in a diff. `.env`, `auth_dev.db` and `projects/` are all gitignored,
so none of them appears in a code review either.

Two of these were, until recently, invisible in another way: a bundled `.env`
also carries a cwd-relative `DATABASE_URL`, which used to CRASH the frozen app
at startup. That crash was, accidentally, the only thing standing between a
directory sweep and a shipped credential. `build_environment` now pins
`DATABASE_URL`, so a bundled `.env` produces an app that works perfectly and
leaks. Removing the crash is what makes this check load-bearing.

Checked by NAME anywhere in the tree, not by path, because the layout inside a
`.app` differs from a onedir build and both differ on Windows.
"""
from __future__ import annotations

import plistlib
import sys
from pathlib import Path

# Exact basenames that must never appear.
FORBIDDEN_FILES = {
    "auth_dev.db",       # a password hash plus absolute developer paths
    "auth_dev.db-wal",
    "auth_dev.db-shm",
    "pypsa-gui.db",      # a real user's database, if a build ran from app-data
    # Written by `local_settings.py` into app-data and holds a live Anthropic
    # key. On the forbidden list for the same reason `.env` is: a build that
    # ever ran from an app-data directory would otherwise bundle it.
    "local-settings.json",
    # `local_settings.write_api_key`'s own atomic-write temp file
    # (`path.with_name(path.name + ".tmp")`, `local_settings.py`). It is
    # written with the SAME live key before `os.replace` renames it onto
    # `local-settings.json` — so a crash (or a build run) between the
    # `os.open` and the `os.replace` leaves this file behind holding the
    # same secret. Listed separately, as its own exact basename, rather than
    # relying on a `.tmp` suffix rule: the rest of this module matches by
    # exact basename on purpose, and a generic `.tmp` rule would be a much
    # broader (and untested) change for one file.
    "local-settings.json.tmp",
    # `.env`-shaped but not caught by `FORBIDDEN_PREFIXES` below: some
    # deployments (and at least one developer script) write the runtime
    # override file as `user.env` rather than `.env`, and it carries the same
    # live `ANTHROPIC_API_KEY` / `SECRET_KEY` pair. A build run from a
    # directory holding that file would otherwise sail through the prefix
    # check on a technicality.
    "user.env",
    # `llm_config.save_profiles` writes this into app-data (Task 2, plan
    # 2026-08-14). It never holds a raw key — `key_env` is derived, never
    # stored — but it can hold a per-profile `base_url` a user considers
    # private, and a `custom` profile's presence there is exactly the kind of
    # thing a build run from a live app-data directory would otherwise ship
    # by accident, same class of mistake as `local-settings.json` above.
    "llm-profiles.json",
    "llm-profiles.json.unreadable",  # the old one, kept when it could not be read
}

# Anything starting `.env`, not an enumeration of the two that exist today.
# The rest of this file matches by NAME ANYWHERE IN THE TREE precisely so it
# survives layout changes — but the secret list itself was a list of current
# filenames, which is the same brittleness one level down. `.env.local` and
# `.env.production` are gitignored by convention, so they are exactly the ones
# a reviewer would never see in a diff.
FORBIDDEN_PREFIXES = (".env",)

# Directory names that must never appear. `projects` is 113 MB of real user
# work; the others are development state that would ship absolute local paths.
FORBIDDEN_DIRS = {
    "projects",
    "flat_projects",
    ".pixi",
    "node_modules",
    ".git",
}

# Suffixes that are secret-shaped wherever they turn up.
FORBIDDEN_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keychain", ".db"}

# PUBLIC certificate material that legitimately ships. The suffix rule above is
# about PRIVATE keys; a CA bundle is the opposite — it is public by design and
# TLS breaks without it. Found by running this gate on the first real build,
# where `certifi/cacert.pem` was its only complaint: a false positive on the
# one file the app cannot work without.
#
# Kept as an exact-basename allowlist rather than a path or a directory rule,
# because the layout differs between a `.app`, a onedir build and Windows.
ALLOWED_DESPITE_SUFFIX = {
    "cacert.pem",       # certifi
    # PROJ's coordinate-reference database, 9 MB, shipped by pyproj and
    # REQUIRED. Measured the hard way: when a running app lost access to this
    # file, saving a project failed with
    #   CRSError: Invalid projection: EPSG:4326 (... SQLite ... disk I/O error)
    # so a `.db` rule without this entry would fail every build, and "nothing
    # legitimate ships a .db" is not true of this bundle.
    "proj.db",
}

# What SHOULD be there. Absence is not fatal here — a missing template breaks
# the app loudly on first use, which is a different (and recoverable) problem —
# but reporting it turns one manual check into zero.
EXPECTED = (
    "project_templates", "matpower.jinja2", "alembic", "spa.html",
    # The planning → dynamics pipeline (increment 6): gridspine's unit-template
    # library and pandapower's IEEE 39-bus case. Both are `__file__`-relative
    # data the code reads at run time, so a bundle without them launches fine
    # and 500s on the first study.
    "case39_units.yaml", "case39.json",
    # The decision study (guided investment study MVP-1, S9): the report's
    # template and the sector load profiles, both read `__file__`-relative.
    # Without them the app launches and the first report or profile-based
    # study answers 500. (U2 WP10: the study's other defaults are the generic
    # defaults pack, checked below; the old library CSVs and YAML are gone.)
    "decision_report.html.j2", "study_library", "load_profiles",
    "commercial_office.csv", "industrial_two_shift.csv",
    # python-docx's own template, read by `docx.Document()` for the report's
    # DOCX (gate S9 [S3]).
    "default.docx",
    # Class-C profile packs (P15): read by `stress.py` at scenario save/run.
    "synth_dunkelflaute.json",
    # Not-via-chat entries and their fragment folder (RETRO-FRAG-1): read beside
    # `services/not_via_chat.py` at import; without the folder every fragment entry is lost.
    "not_via_chat.json", "not_via_chat.d",
    # The Parameter guide folder, read beside `services/asset_schema/catalogue.py`.
    "group.general.md",
)

# Info.plist usage-description keys macOS TCC requires before the app may
# touch speech recognition / the microphone — see `pypsa-gui.spec`'s
# `info_plist` block for why each one is there. Missing either is not a
# broken build, it is a build that LAUNCHES FINE and is hard-killed by the OS
# (TCC namespace, not a Python exception, nothing in pypsa-gui.log) the
# instant the chat panel's mic button is used. A future spec edit that drops
# one of these — e.g. someone "tidying" the info_plist dict — must fail this
# gate rather than ship an app that dies on first mic use.
REQUIRED_PLIST_KEYS = (
    "NSSpeechRecognitionUsageDescription",
    "NSMicrophoneUsageDescription",
)


def scan(root: Path) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    seen: set[str] = set()

    for path in root.rglob("*"):
        name = path.name
        seen.add(name)
        try:
            rel = path.relative_to(root)
        except ValueError:  # pragma: no cover - rglob yields descendants
            rel = path

        if path.is_dir():
            if name in FORBIDDEN_DIRS:
                problems.append(f"FORBIDDEN DIRECTORY  {rel}")
            continue

        if name in FORBIDDEN_FILES or name.startswith(FORBIDDEN_PREFIXES):
            problems.append(f"FORBIDDEN FILE       {rel}")
        elif path.suffix.lower() in FORBIDDEN_SUFFIXES and name not in ALLOWED_DESPITE_SUFFIX:
            problems.append(f"SECRET-SHAPED FILE   {rel}")

    missing = [want for want in EXPECTED if want not in seen]
    missing += check_rooted(root)
    return problems, missing


# Files a `__file__`-relative read resolves against the _MEIPASS root, so a
# right basename in the wrong folder still 500s. Anchored on `alembic.ini`,
# which the spec writes to "." — i.e. that same root.
ROOTED = (
    # `stress.PROFILE_PACK_DIR` = parents[2] of services/adequacy/stress.py.
    "data/eh_class_c/synth_dunkelflaute.json",
    # `services.guides.GUIDE_DIR` = parents[1] of services/guides.py (P21).
    "data/guides/eh_fmea_guide.json",
    # `routers.projects._PROJECT_TEMPLATES_DIR` = parents[1] of
    # routers/projects.py; the P19 EH templates are loaded from it BY FILE
    # PATH (merge review N8) — a basename match elsewhere is not enough.
    "project_templates/eh_templates.py",
    # The chat harness's Markdown (issue 10): `harness.prompts._DIR` is the
    # parent of `harness/prompts/__init__.py`, i.e. `harness/prompts/` under
    # the root; `chat_service` reads these at import, so the frozen app does
    # not start without them. One probe per folder.
    "harness/prompts/base_identity.md",
    "harness/workflows/hub-design.md",
    "harness/skills/grill/SKILL.md",
    # The generic defaults pack (IC U1 a): `defaults_pack.loader.VERSIONS_DIR` =
    # parents[0] of services/library/defaults_pack/loader.py / "versions"; one
    # manifest per vendored version.
    "services/library/defaults_pack/versions/2026-10-05/manifest.json",
    "services/library/defaults_pack/versions/2026-10-07/manifest.json",
    "services/library/defaults_pack/versions/2026-10-13/manifest.json",
    "services/library/defaults_pack/versions/2026-10-20/manifest.json",
    # GS-2b typed cost units: the first typed EU version.
    "services/library/defaults_pack/versions/2026-10-22/manifest.json",
    # Campus-IC 03A: the cited campus reference costs.
    "services/library/defaults_pack/versions/2026-10-23/manifest.json",
    # Refinery gap 2: the electrified heat technologies.
    "services/library/defaults_pack/versions/2026-10-24/manifest.json",
    # MONEY-YEAR-1: the technology-data rows relabelled to 2025 money.
    "services/library/defaults_pack/versions/2026-10-25/manifest.json",
    # Money-year 01: the seed tariffs converted to 2025 money.
    "services/library/defaults_pack/versions/2026-10-26/manifest.json",
    # AS-02: the supercapacitor and high-C-rate battery (split power/energy storage).
    "services/library/defaults_pack/versions/2026-10-30/manifest.json",
    # Campus-library-gaps 01: the 220/110 kV campus transformers.
    "services/library/defaults_pack/versions/2026-11-06/manifest.json",
    # DC-05: the power-architecture chain and capex rows.
    "services/library/defaults_pack/versions/2026-11-07/manifest.json",
    # DC business case 02: the non-energy cost defaults.
    "services/library/defaults_pack/versions/2026-11-10/manifest.json",
    # Campus-library-gaps 03: the 220/110 kV losses (campus sha256 only).
    "services/library/defaults_pack/versions/2026-11-13/manifest.json",
    # DC study chain 02: the CCGT rows (the Energy Hub templates' pack).
    "services/library/defaults_pack/versions/2026-12-03/manifest.json",
    # DC study chain 42: the simple-cycle gas turbine rows.
    "services/library/defaults_pack/versions/2026-12-04/manifest.json",
    # DC study chain 03: the fuel-cell rows.
    "services/library/defaults_pack/versions/2026-12-07/manifest.json",
    "services/library/defaults_pack/versions/2026-12-13/manifest.json",
    # DC review 08: the harmonic filter price.
    "services/library/defaults_pack/versions/2026-12-18/manifest.json",
    # LG-05 PR2: the cables' r_basis (campus sha256 only).
    "services/library/defaults_pack/versions/2026-12-19/manifest.json",
    # integrated design 27 (110/33 kV transformers)
    "services/library/defaults_pack/versions/2026-12-22/manifest.json",
    # integrated design 06 (33/11 kV transformer prices)
    "services/library/defaults_pack/versions/2026-12-24/manifest.json",
    # E5-31 (the gas genset is a gas engine)
    "services/library/defaults_pack/versions/2026-12-25/manifest.json",
    # E6-10 (rated current of a switchgear bay)
    "services/library/defaults_pack/versions/2026-12-26/manifest.json",
    # The shipped common Library items (GS-EU P2d): `common.COMMON_DIR` = the module's
    # sibling `common_items/`; one probe per shipped kind.
    "services/library/common_items/tariff/nl-tennet-2026-hs.json",
    "services/library/common_items/contract/eu-ppa-pay-as-produced.json",
    # GS-2 regional cost packs (`<date>+<region>`), one manifest per region.
    "services/library/defaults_pack/versions/2026-10-21+ca_federal/manifest.json",
    "services/library/defaults_pack/versions/2026-10-21+uk/manifest.json",
    "services/library/defaults_pack/versions/2026-10-21+us_federal/manifest.json",
    "services/library/defaults_pack/versions/2026-10-22+ca_federal/manifest.json",
    "services/library/defaults_pack/versions/2026-10-22+uk/manifest.json",
    "services/library/defaults_pack/versions/2026-10-22+us_federal/manifest.json",
    "services/library/defaults_pack/versions/2026-10-26+ca_federal/manifest.json",
    "services/library/defaults_pack/versions/2026-10-26+uk/manifest.json",
    "services/library/defaults_pack/versions/2026-10-26+us_federal/manifest.json",
    "services/library/defaults_pack/versions/2026-12-20+ca_federal/manifest.json",
    "services/library/defaults_pack/versions/2026-12-20+uk/manifest.json",
    "services/library/defaults_pack/versions/2026-12-20+us_federal/manifest.json",
    # The EU cost references (GS-EU): `europe_reference._DATA_FILE` = the module's
    # sibling `reference_data/`; the reader refuses to run without its pinned bytes.
    "services/library/reference_data/eu-dea-2026-08.json",
    # LG-07: the display-only electrolyser lifecycle boundary; its loader refuses without these bytes.
    "services/library/reference_data/eu-dea-2026-08-h2-lifecycle.json",
    # LG-06: the display-only battery reference; its loader refuses without these bytes.
    "services/library/reference_data/eu-dea-2026-08-storage-battery.json",
    # A template's price series (IPP ticket 02): `routers.projects._mint_template_series` reads
    # them by path under `_PROJECT_TEMPLATES_DIR`.
    "project_templates/eh_ipp_hybrid/price_series/meta.json",
)


def _frozen_roots(root: Path) -> list[Path]:
    return [p.parent for p in root.rglob("alembic.ini") if p.is_file()]


def check_rooted(root: Path) -> list[str]:
    roots = _frozen_roots(root)
    return [f"{rel} (beside alembic.ini)" for rel in ROOTED
            if not any((r / rel).is_file() for r in roots)]


# The chat tool fragments (RETRO-FRAG-1): `harness/tool_fragments.py` finds them
# with `pkgutil.iter_modules`, so a module the build left out is a tool missing
# from the app with nothing failing (a pair left out whole is not even unpaired).
# The spec lists them from this same source tree (`FRAGMENT_PACKAGES` there) and
# writes them out as files (`module_collection_mode` "pyz+py").
FRAGMENT_PACKAGES = ("harness.catalogue_tools", "services.chat_dispatchers")
_BACKEND = Path(__file__).resolve().parents[1]


def check_fragments(root: Path) -> list[str]:
    """Every fragment module in the source tree is a file in the bundle."""
    roots = _frozen_roots(root)
    problems: list[str] = []
    for package in FRAGMENT_PACKAGES:
        rel = Path(*package.split("."))
        sources = sorted((_BACKEND / rel).glob("[!_]*.py"))
        if not sources:
            problems.append(
                f"NO FRAGMENT SOURCES        {(_BACKEND / rel).as_posix()} has no fragment "
                "modules to check against; run from the repository checkout"
            )
        for src in sources:
            if not any(
                (r / rel / src.name).is_file() or (r / rel / f"{src.stem}.pyc").is_file()
                for r in roots
            ):
                problems.append(
                    f"MISSING TOOL FRAGMENT      {(rel / src.name).as_posix()} "
                    "(beside alembic.ini): the app would run without its tools"
                )
    return problems


def check_info_plist(root: Path) -> list[str]:
    """Assert the TCC usage-description keys are present and non-empty.

    Checked against the BUILT `Contents/Info.plist`, not the `.spec` source —
    a key can be in the spec dict and still be dropped by PyInstaller, so
    only the artifact is proof.
    """
    plist_path = root / "Contents" / "Info.plist"
    if not plist_path.is_file():
        return [f"MISSING Info.plist        {plist_path}"]

    with plist_path.open("rb") as fh:
        try:
            data = plistlib.load(fh)
        except Exception as exc:  # noqa: BLE001 - report, don't crash the gate
            return [f"UNREADABLE Info.plist      {plist_path}: {exc}"]

    problems: list[str] = []
    for key in REQUIRED_PLIST_KEYS:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            problems.append(
                f"MISSING USAGE DESCRIPTION  {key} not present/non-empty in "
                f"Contents/Info.plist — the app will be killed by TCC the "
                f"instant it is exercised"
            )
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[0])
        print(f"usage: {Path(argv[0]).name} <bundle-directory>")
        return 2

    root = Path(argv[1]).expanduser().resolve()
    if not root.is_dir():
        print(f"not a directory: {root}")
        return 2

    problems, missing = scan(root)
    problems += check_info_plist(root)
    problems += check_fragments(root)

    if missing:
        print(f"WARNING: expected content not found in the bundle: {', '.join(missing)}")

    if problems:
        print(f"\nREFUSING THIS BUILD — {len(problems)} problem(s) in {root}:\n")
        for line in problems:
            print("   " + line)
        print(
            "\nFix the `datas` allowlist in the .spec. Do NOT delete the files "
            "from the bundle and ship it: the next build reproduces them."
        )
        return 1

    print(f"clean: no secrets or user data found in {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

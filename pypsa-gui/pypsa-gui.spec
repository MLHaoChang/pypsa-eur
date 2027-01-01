# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for the PyPSA GUI desktop app (workstream I, macOS first).

Build from the PIP-WHEEL venv described by `gui-requirements.txt`, never from
the pixi/conda environment (D14). Freezing a conda env produces a build that
works on the developer's box and fails on a clean machine — and it drags in
xarray's installed backend entry points (boto3, rasterio, cfgrib, distributed),
which the app never uses and which were measured loading at netCDF-IO time only
because they were present.

    pyinstaller pypsa-gui/pypsa-gui.spec --noconfirm
    python pypsa-gui/backend/smoke/check_bundle.py "dist/GridSpine.app"

**The second command is not optional.** See `datas` below.
"""
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

# `SPECPATH` is what PyInstaller defines; `__file__` is not available here.
ROOT = Path(SPECPATH).resolve()          # noqa: F821 - injected by PyInstaller
BACKEND = ROOT / "backend"
FRONTEND_DIST = ROOT / "frontend" / "dist"

# Set to a full certificate name to sign; absent means an ordinary unsigned
# build. Read here rather than hardcoded so the same spec serves both, and so
# CI can sign without editing a tracked file.
CODESIGN_IDENTITY = os.environ.get("CODESIGN_IDENTITY") or None
ENTITLEMENTS = str(ROOT / "entitlements.plist") if CODESIGN_IDENTITY else None
if CODESIGN_IDENTITY and not Path(ENTITLEMENTS).is_file():
    # Signing WITHOUT entitlements is worse than not signing: it notarises,
    # staples, ships — and then the hardened runtime kills CPython on the
    # user's machine, so the first evidence arrives after distribution.
    raise SystemExit(f"CODESIGN_IDENTITY is set but {ENTITLEMENTS} is missing")

if not FRONTEND_DIST.is_dir():
    raise SystemExit(
        f"{FRONTEND_DIST} is missing. `npm run build` first — `dist/` is "
        f"gitignored, and without it the app serves a 503 page instead of the "
        f"SPA, which looks like a broken backend."
    )

# ── datas: an ALLOWLIST, never a directory sweep ────────────────────────────
#
# The tidy-looking line is `('backend', '.')`. It also ships:
#
#   backend/.env        a real ANTHROPIC_API_KEY and the SECRET_KEY that signs
#                       session cookies — identical in every install
#   backend/auth_dev.db a password hash and absolute developer paths
#   backend/projects/   113 MB of real user projects
#
# All three are gitignored, so a sweep is invisible in a code review too. Every
# other packaging mistake is a broken build you fix; this one is a published
# credential with no recall. `smoke/check_bundle.py` fails the build on any of
# them — run it on the output, every time.
#
# Note the hazard got WORSE, not better, when the launch was fixed: a bundled
# `.env` carries a cwd-relative DATABASE_URL that used to crash the frozen app
# at startup. That crash was accidentally the only thing catching a sweep.
# `build_environment` now pins DATABASE_URL, so a bundled `.env` yields an app
# that works perfectly and leaks.
datas = [
    (str(BACKEND / "project_templates"), "project_templates"),
    (str(BACKEND / "templates" / "matpower.jinja2"), "templates"),
    # The decision study (guided investment study MVP-1, S9). Both are read
    # `__file__`-relative, like `presets.json` below: `services/study/
    # render_html.py` resolves `parents[2] / "templates"` and `services/study/
    # packs.py` resolves `parents[2] / "study_library" / "load_profiles"`,
    # i.e. _MEIPASS root under `pathex=[str(BACKEND)]`. Since U2 WP10 the
    # study's defaults are the generic defaults pack (below); of the old
    # vendored library only the sector load profiles remain (Q7). The runtime
    # never downloads them. `tests/test_packaging_requirements.py` rebuilds
    # this layout and loads both modules from it.
    (str(BACKEND / "templates" / "decision_report.html.j2"), "templates"),
    (str(BACKEND / "study_library" / "load_profiles"), "study_library/load_profiles"),
    # `local_bootstrap` runs `alembic upgrade head` on every launch and points
    # `script_location` at `<backend>/alembic`, so both must ship.
    (str(BACKEND / "alembic"), "alembic"),
    (str(BACKEND / "alembic.ini"), "."),
    # `services/llm_config.load_presets` resolves this as
    # `Path(__file__).resolve().parent.parent / "presets.json"` from
    # `services/llm_config.py`, i.e. beside the backend package — the same
    # place `alembic.ini` lands (`.`, not `"backend"`: `pathex=[str(BACKEND)]`
    # below puts `services/llm_config.py` at _MEIPASS-root/`services/`, so its
    # `parent.parent` is _MEIPASS root itself).
    (str(BACKEND / "presets.json"), "."),
    # Features chat cannot do: `services/not_via_chat.py` reads its JSON base and
    # fragment folder beside itself at import (RETRO-FRAG-1), so both keep the
    # `services/` layout under _MEIPASS. Without them the app does not start.
    (str(BACKEND / "services" / "not_via_chat.json"), "services"),
    (str(BACKEND / "services" / "not_via_chat.d"), "services/not_via_chat.d"),
    # One name per result figure (guided-results 04): `services/figure_words.py`
    # reads `figure_words.json` beside itself at import; without it the app does not start.
    (str(BACKEND / "services" / "figure_words.json"), "services"),
    # The Parameter guide (expert-catalogue 01a): `services/asset_schema/catalogue.py`
    # reads `guide/<id>.md` beside itself; without it every guide body is empty.
    (str(BACKEND / "services" / "asset_schema" / "guide"), "services/asset_schema/guide"),
    # Class-C synthetic profile packs (P15): `services/adequacy/stress.py`
    # resolves `parents[2] / "data" / "eh_class_c"`, i.e. _MEIPASS root.
    (str(BACKEND / "data" / "eh_class_c"), "data/eh_class_c"),
    # In-app guide catalogue (P21): `services/guides.py` resolves
    # `parents[1] / "data" / "guides"`, i.e. _MEIPASS root.
    (str(BACKEND / "data" / "guides"), "data/guides"),
    # The chat harness's Markdown (prompts, workflows, skills; chat harness
    # issue 10). Each loader resolves `Path(__file__).resolve().parent` of
    # `harness/<part>/__init__.py`, which under _MEIPASS is
    # `harness/<part>/`, so the data must keep that exact layout. The prompt
    # fragments are not optional: `harness/loop.py` reads them at
    # import, so a bundle without them does not start.
    (str(BACKEND / "harness" / "prompts"), "harness/prompts"),
    (str(BACKEND / "harness" / "workflows"), "harness/workflows"),
    (str(BACKEND / "harness" / "skills"), "harness/skills"),
    # The frozen assurance contracts `GET /api/chat/reliability/contracts`
    # serves; `harness/assurance_contracts.py` reads it beside itself.
    (str(BACKEND / "harness" / "assurance_contracts.v1.json"), "harness"),
    # LG-21: the reviewed research host list `harness/providers/research_egress.py`
    # reads beside itself; without it every research turn is refused (fail closed).
    (str(BACKEND / "harness" / "providers" / "research_hosts.json"), "harness/providers"),
    # The generic defaults pack (IC U1 a): `services/library/defaults_pack/
    # loader.py` resolves `Path(__file__).parent / "versions"`; the loader is a
    # module (collected by import), its data files are not.
    (str(BACKEND / "services" / "library" / "defaults_pack" / "versions"),
     "services/library/defaults_pack/versions"),
    # Which pack a site's region reads (LIBRARY-REGION-1): `defaults_pack/region.py` reads
    # `regions.json` beside itself; without it `pack_for_site` fails, also for Europe.
    (str(BACKEND / "services" / "library" / "defaults_pack" / "regions.json"),
     "services/library/defaults_pack"),
    # The shipped (common) Library items (GS-EU P2d): `services/library/common.py`
    # reads `Path(__file__).with_name("common_items")`, a data folder beside the module.
    (str(BACKEND / "services" / "library" / "common_items"),
     "services/library/common_items"),
    # The shipped EU cost references (GS-EU): `services/library/europe_reference.py`
    # reads `Path(__file__).with_name("reference_data")`, a data folder beside the module.
    (str(BACKEND / "services" / "library" / "reference_data"),
     "services/library/reference_data"),
    # The price outlook (library review, task 76): `services/library/price_outlook/outlook.py`
    # reads the publishers' files and `rule.json` from its own folder.
    (str(BACKEND / "services" / "library" / "price_outlook"),
     "services/library/price_outlook"),
    # The SPA the backend serves in local mode. `settings.frontend_dist`
    # resolves `<backend>/../frontend/dist`, which under _MEIPASS means this
    # exact layout.
    (str(FRONTEND_DIST), "frontend/dist"),
]

# Distributions whose `importlib.metadata` is read at runtime. Without these the
# frozen app raises PackageNotFoundError instead of starting.
for dist in ("pypsa", "linopy", "xarray", "fastapi", "uvicorn", "starlette",
             "pydantic", "SQLAlchemy", "alembic", "pywebview",
             # `plotly/__init__.py:34` runs
             # `importlib.metadata.version("plotly")` UNCONDITIONALLY at
             # import, and `import pypsa` pulls in `pypsa.plot` -> plotly. Both
             # verified in the build venv. The frozen app launches today only
             # because PyInstaller's contributed plotly hook happens to supply
             # the metadata — i.e. by accident of third-party hook behaviour
             # rather than by anything this file says. Spec §5.10 lists it;
             # declared here so a hook change cannot turn it into
             # PackageNotFoundError on a user's machine.
             "plotly"):
    try:
        datas += copy_metadata(dist)
    except Exception:                      # noqa: BLE001 - absent in some builds
        pass

# xarray and pypsa both resolve backends through entry points at first use.
datas += collect_data_files("xarray", includes=["**/*.yaml", "**/*.yml"])
datas += collect_data_files("pypsa", includes=["**/*.csv", "**/*.yaml"])
# python-docx opens its bundled `templates/default.docx` (and the part
# templates beside it) on every `Document()`; the report writer
# (`services/reports/`) does that for the built-in report template.
# The decision report's DOCX (`services/study/render_docx.py`): python-docx's
# `Document()` opens `docx/templates/default.docx` `__file__`-relative, and
# `docx/parts/*.py` read `parts/../templates/*.xml` — the same
# `optimization/../data` shape as pypsa, hence `pyz+py` below as well
# (gate S9 [S3]). Without them `report.docx` 500s in the frozen app only.
# One call covers both: the whole package's data is a superset of
# `includes=["templates/*"]`.
datas += collect_data_files("docx")

# ── the planning → dynamics pipeline (gridspine; increment 6) ───────────────
#
# `gridspine/` lives at the REPO ROOT, beside `pypsa-gui/`, and reaches the
# bundle through `pathex` below rather than through the venv: pixi's editable
# install is a setuptools import-finder hook, which PyInstaller cannot follow,
# and a copy in site-packages would freeze stale code. Its unit-template
# library is `__file__`-relative YAML; pandapower's IEEE 39-bus case is a
# `__file__`-relative JSON (`pandapower/networks/_get_cases_path`). Both are
# data, not code, so both are collected here and both packages are written
# out as real directories below (`module_collection_mode`).
GRIDSPINE = ROOT.parent / "gridspine"
if not (GRIDSPINE / "templates" / "data" / "case39_units.yaml").is_file():
    raise SystemExit(f"{GRIDSPINE} is missing or has no templates/data — build from a full checkout")
datas += [(str(GRIDSPINE / "templates" / "data"), "gridspine/templates/data")]
datas += collect_data_files("pandapower", includes=["**/*.json", "**/*.csv"])

# ── hiddenimports: MEASURED, not guessed ────────────────────────────────────
#
# Taken from a run that built a tiny network, solved it with HiGHS, wrote a
# netCDF and read it back, diffing `sys.modules` at each stage. PyInstaller's
# static analysis sees none of these, so each omission is a runtime failure in
# the shipped app rather than a build error.
#
# The spec's original guess was "uvicorn, xarray backends, highspy, netCDF4,
# unpickler targets". The measurement found 36 distributions loading only at
# solve or IO time.
hiddenimports = [
    # solve time
    "highspy",
    "dask", "dask.array", "dask.dataframe",
    "toolz", "tlz",
    "yaml", "psutil", "tblib",
    # netCDF IO
    "netCDF4", "netCDF4.utils", "cftime",
    "scipy.sparse.csgraph._validation",
    # uvicorn's own late imports
    "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.asyncio",
    "uvicorn.protocols", "uvicorn.protocols.http",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets", "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    # Resolved by URL string, never imported by name. `pysqlite3` is NOT here:
    # the app uses the stdlib `sqlite3`, and listing the third-party package
    # only produced `ERROR: Hidden import 'pysqlite3' not found` on every build.
    #
    # Three entries were removed after the first build from the pip venv said
    # so — `cytoolz`, `scipy.special._cdflib` and `pysqlite3` are all present in
    # the CONDA environment the hidden-import measurement was taken in, and
    # absent from the wheel venv this actually builds from. The measurement was
    # right about what loads lazily; it was taken in the wrong environment.
    "sqlalchemy.dialects.sqlite",
    # the desktop shell
    "webview", "webview.platforms.cocoa",
    # the planning → dynamics pipeline (increment 6). Measured by diffing
    # sys.modules across a 24 h study with screening on, in the Linux sibling
    # of this venv (`.build-venv-linux`, same requirements): gridspine imports
    # pandapower and lightsim2grid at MODULE scope, so static analysis sees
    # them, and the only lazily loaded third-party module not already listed
    # above was cloudpickle (dask's). The gridspine entry modules are named
    # because the backend imports them inside a try/except — analysable today,
    # spelled out so a future change to that guard cannot drop the package
    # from the bundle without a build error.
    "cloudpickle",
    # The decision report's charts (`services/study/report_charts.py`) pick
    # Agg by NAME (`matplotlib.use("Agg")`) and `Figure.savefig(format="png")`
    # finds its canvas through a string table, so no import of the backend is
    # visible to static analysis. PyInstaller's matplotlib hook detects the
    # `use()` call today; declared here so the report does not depend on it.
    "matplotlib.backends.backend_agg",
    "gridspine.drivers.study", "gridspine.drivers.status",
    # `gridspine_service` imports `check_external` from it inside the gridspine
    # guard; the packaging test derives the guarded imports and this was the
    # one it named (red on master since #58).
    "gridspine.drivers.year_study",
    # `drivers.readback` reached that guard with the PowerFactory read-back
    # (increment 6) and never reached this list. Analysis follows a try/except
    # import today, so this is not a fix for a broken build — it is the rule
    # stated just above, applied to the module that slipped it. Enforced now
    # by `test_the_spec_names_every_gridspine_module_the_backend_guard_imports`,
    # which derives the list from the guard instead of trusting this one.
    "gridspine.drivers.readback",
    "gridspine.drivers.capacity",
    "gridspine.drivers.connection",
    # run freshness (project-io 07): `run_inputs`, imported by the gridspine guard
    "gridspine.drivers.freshness",
    "gridspine.drivers.campus_study",
    # the island checks' worker pool, imported by the campus service's guard
    # (it runs serially in a frozen app; `parallel.workers`)
    "gridspine.static.parallel",
    # `drivers.year_study` (check_external, increment 7) reached the guard on
    # master and missed this list; the guard test caught it at the merge.
    "gridspine.drivers.year_study",
    # The model importers (IMPORTS-1). `ingest.import_result` finds each one
    # with find_spec and imports it only when it runs, so analysis never sees
    # them; `test_declared_importer_modules_are_frozen_into_the_app` keeps this
    # list equal to `import_result.DECLARED`. Until an importer lands, its
    # entry only logs "hidden import not found" and the app lists it as absent.
    "gridspine.ingest.import_result",
    "gridspine.ingest.excel_import", "gridspine.ingest.psse_import",
    "gridspine.ingest.dgs_import", "gridspine.ingest.plexos_import",
    "gridspine.schema.contracts", "gridspine.templates.unit_params",
]


# The chat tool fragments (RETRO-FRAG-1): `harness/tool_fragments.py` finds
# them with `pkgutil.iter_modules` at import, which analysis cannot follow, so
# every module is listed from the source tree here, and both packages are also
# written out as real directories (`module_collection_mode` below) so the walk
# sees plain files as well as the archive. A frozen app that finds no fragment
# refuses to start rather than run with tools missing.
def _fragment_modules(package):
    folder = BACKEND.joinpath(*package.split("."))
    return [package] + [f"{package}.{p.stem}" for p in sorted(folder.glob("[!_]*.py"))]


FRAGMENT_PACKAGES = ("harness.catalogue_tools", "services.chat_dispatchers")
for _pkg in FRAGMENT_PACKAGES:
    hiddenimports += _fragment_modules(_pkg)

# Present in the CONDA env and pulled in by xarray's entry-point scan; absent
# from the pip venv this is built from. Listed here so the next reader knows
# they were considered and deliberately excluded rather than forgotten.
excludes = [
    "boto3", "botocore", "s3transfer", "distributed",
    "rasterio", "rioxarray", "cfgrib", "eccodes", "gribapi",
    "cartopy",                     # spec §I.2: defensive, large, unused
    "tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6",
    "IPython", "jupyter", "notebook", "nbformat",
    "pytest", "_pytest",
    # FOUND BY THE FROZEN PROBE (increment 6), not by analysis: pandapower's
    # `networks/*.py` do `from pandapower.__init__ import pp_dir`. In a normal
    # interpreter that re-executes `pandapower/__init__.py` as a module named
    # `pandapower.__init__` with the SAME `__file__`, so `pp_dir` agrees.
    # PyInstaller freezes `pandapower.__init__` as its own package-shaped
    # module at `pandapower/__init__/__init__.py`, whose `pp_dir` is one level
    # too deep — and `pn.case39()` then looks for its JSON under
    # `pandapower/__init__/networks/…`, which does not exist. Excluding the
    # name makes the frozen importer fall through to the on-disk source that
    # `pyz+py` writes, which is exactly the normal-interpreter behaviour.
    "pandapower.__init__",
]

a = Analysis(                              # noqa: F821 - injected
    [str(BACKEND / "desktop" / "gui.py")],
    # The repo root SECOND: the backend's own modules win any name clash, and
    # `gridspine` is the only thing the root contributes (see the datas note).
    pathex=[str(BACKEND), str(ROOT.parent)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    # ── packages that must exist as REAL DIRECTORIES on disk ────────────────
    #
    # Measured on the first frozen build, which died on the splash with:
    #
    #   FileNotFoundError: .../Contents/Frameworks/pypsa/optimization/../data/variables.csv
    #
    # `pypsa/optimization/constraints.py` does a `__file__`-relative
    # `read_csv("../data/variables.csv")` AT IMPORT TIME. The data file was
    # collected correctly and is present — but by default the package's code
    # goes into the PYZ archive, so `pypsa/optimization/` never exists as a
    # directory, and POSIX cannot resolve `optimization/../data` through a
    # path component that is not there. The file being present is exactly why
    # this is confusing to debug: the error names a path whose target exists.
    #
    # `pyz+py` keeps the archive copy and ALSO writes the package out, so
    # `__file__` resolves the way the library assumes.
    module_collection_mode={
        "pypsa": "pyz+py",
        "linopy": "pyz+py",
        # Same `__file__`-relative data reads (increment 6): gridspine's
        # `templates/unit_params.py` opens `Path(__file__).parent / "data"`,
        # pandapower's `networks` opens `pp_dir/networks/...json`.
        "gridspine": "pyz+py",
        "pandapower": "pyz+py",
        # `docx/parts/*.py` open `parts/../templates/…` (see `datas`).
        "docx": "pyz+py",
        # The chat tool fragments, walked by pkgutil (see FRAGMENT_PACKAGES).
        "harness.catalogue_tools": "pyz+py",
        "services.chat_dispatchers": "pyz+py",
    },
)

# ── free size wins (spec §I.3) ──────────────────────────────────────────────
#
# MEASURED against the shipped bundle rather than taken from the spec's list.
# Two of the three §I.3 targets — `pydeck/nbextension/static/index.js.map`
# (18 MB) and `plotly/labextension` (4.6 MB) — are ALREADY absent from a build
# made in the pip-wheel venv, so the spec's "~28 MB" is a conda-environment
# number. Only this one survives, at 4.8 MB.
#
# `widgetbundle.js` is plotly's ipywidgets renderer for Jupyter. This app draws
# its charts in the SPA and never constructs a FigureWidget, so it is dead
# weight in a desktop bundle. Pruned by suffix, not by absolute path, because
# the collected name differs between onedir and .app layouts.
_PRUNE_SUFFIXES = (
    "plotly/package_data/widgetbundle.js",
    "pydeck/nbextension/static/index.js.map",
    "plotly/labextension",
)


def _pruned(entries):
    kept, dropped = [], []
    for entry in entries:
        name = str(entry[0]).replace("\\", "/")
        if any(name.endswith(sfx) or f"/{sfx}" in name for sfx in _PRUNE_SUFFIXES):
            dropped.append(name)
        else:
            kept.append(entry)
    for name in dropped:
        print(f"pypsa-gui.spec: pruned {name}")
    return kept


a.datas = _pruned(a.datas)

pyz = PYZ(a.pure)                          # noqa: F821 - injected

exe = EXE(                                 # noqa: F821 - injected
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GridSpine",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                             # UPX breaks code signing on macOS
    console=False,                         # a windowed app: see the note below
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,                      # host arch; no universal2 fat build
    # ── signing (workstream J) ──────────────────────────────────────────────
    #
    # Absent by default, so an unsigned build is still a normal build. Set
    # CODESIGN_IDENTITY to the full certificate name to turn it on:
    #
    #   CODESIGN_IDENTITY="Developer ID Application: NAME (TEAMID)" \
    #     bash pypsa-gui/build-macos.sh
    #
    # Signing HERE rather than with `codesign --deep` afterwards is the whole
    # point: PyInstaller signs every nested binary as it collects them, and
    # this bundle contains several hundred `.so`/`.dylib` files. `--deep` is
    # deprecated by Apple, signs inside-out unreliably at that scale, and a
    # single unsigned nested binary fails notarisation with a report that
    # names the file and nothing else.
    #
    # The entitlements are not optional once signed: notarisation requires the
    # hardened runtime, and the hardened runtime kills CPython without them.
    # See `entitlements.plist` — each key is justified there.
    codesign_identity=CODESIGN_IDENTITY,
    entitlements_file=ENTITLEMENTS,
)

coll = COLLECT(                            # noqa: F821 - injected
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="GridSpine",
)

app = BUNDLE(                              # noqa: F821 - injected
    coll,
    name="GridSpine.app",
    # Generated by `assets/make_icon.py`, not hand-drawn — so it can be
    # regenerated rather than being a binary nobody dares touch. Ten images,
    # DRAWN PER SIZE: a 1024 render downsampled to 32 turns the outer ring into
    # mush, so below 64 px the ring is dropped and the strokes fattened. That
    # is what iconsets are for.
    icon=str(ROOT / "assets" / "PyPSAStudio.icns"),
    bundle_identifier="org.pypsa.studio",
    info_plist={
        # A Finder-launched .app has cwd `/`. Everything the app resolves must
        # be absolute — acceptance step 9 exists for exactly this, and found a
        # cwd-relative DATABASE_URL that killed the launch.
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "14.0",   # netCDF4's arm64 wheel floor
        "CFBundleShortVersionString": "0.1.0",
        # The MACHINE-readable build number, distinct from the marketing
        # string above. D9's updater and any stapling workflow key off this
        # one, and it is awkward to retrofit once builds are in the wild:
        # a version that only ever existed as "0.1.0" gives an updater nothing
        # to compare.
        "CFBundleVersion": "0.1.0",
        # The chat panel's mic button (`useSpeechToText` / `ChatPanel.tsx`)
        # dictates into the message box via the Web Speech API. macOS denies
        # the microphone outright to a bundle that does not declare why it
        # wants one, and TCC kills the whole process the instant recognition
        # starts — a hard termination, not a Python exception, with nothing in
        # `pypsa-gui.log`. Measured before adding these: a WKWebView exposes
        # `webkitSpeechRecognition`, `.start()` runs, and it fires
        # `not-allowed` — the signature of a permission refusal rather than a
        # missing API. On-device recognition captures audio through the
        # microphone, so BOTH keys are required: shipping only the speech one
        # moves the same kill to the microphone check. The strings are shown
        # verbatim in the OS prompt, so they name the feature rather than
        # saying "this app uses speech recognition".
        #
        # There used to be a SECOND copy of both keys earlier in this dict,
        # with different wording. A dict literal keeps the last value, so that
        # copy shipped nothing and only its comments were read — these two are
        # the strings a user has always seen, and they are now the only ones.
        "NSMicrophoneUsageDescription":
            "GridSpine uses the microphone only while you hold the "
            "dictate button in the assistant, to turn speech into text.",
        "NSSpeechRecognitionUsageDescription":
            "GridSpine uses speech recognition to transcribe what you "
            "dictate to the assistant.",
    },
)

# `console=False` means stdout and stderr are closed handles. Two consequences
# already handled elsewhere, recorded here because they are easy to undo:
#   * file logging is installed before anything else (`bootstrap.install_file_logging`)
#   * `PYPSA_GUI_RESIDENT_CAP` prints `Unknown option` on every boot, and
#     writing to a closed stderr can raise. Tracked in the phase 2a plan.

"""Unsupported chat operations: advisory guidance, never dispatch or access authority.

Routes are explicit so the live-route disposition test detects drift. Broad
provider names are not keywords: switching an existing profile is supported.
"""
from __future__ import annotations

import re
from pathlib import Path

from smoke.json_fragments import extend, extend_items

DISPOSITIONS = ("out of chat", "manual", "unbuilt", "unbuilt; owner to decide later")

NOT_VIA_CHAT: tuple[dict, ...] = (
    {
        'id': 'admin_users_and_orgs',
        'title': 'Admin accounts and organizations',
        'disposition': 'out of chat',
        'reason': 'Account and organization administration is outside chat for security. An authorized administrator must use the Admin page.',
        'page': 'Admin page (/admin)',
        'panel': None,
        'keywords': frozenset({
            'account',
            'accounts',
            'admin',
            'colleague',
            'colleagues',
            'invite',
            'org',
            'organisation',
            'organisations',
            'organization',
            'organizations',
            'smtp',
            'users',
        }),
        'routes': frozenset({
            ('GET', '/api/admin/email/status'),
            ('GET', '/api/admin/legacy-projects'),
            ('GET', '/api/admin/organizations'),
            ('GET', '/api/admin/users'),
            ('POST', '/api/admin/email/test'),
            ('POST', '/api/admin/legacy-projects/{legacy_name}/claim'),
            ('POST', '/api/admin/organizations'),
            ('POST', '/api/admin/users'),
            ('POST', '/api/admin/users/{user_id}/resend-set-password'),
        }),
    },
    {
        'id': 'legacy_project_import',
        'title': 'Claim or import a legacy project folder',
        'disposition': 'out of chat',
        'reason': 'Claiming a legacy folder changes project ownership and is outside chat. Use the Projects page to review and import it.',
        'page': 'Projects page (/projects)',
        'panel': None,
        'keywords': frozenset({
            'claim',
            'folder',
            'legacy',
            'unclaimed',
        }),
        'routes': frozenset({
            ('GET', '/api/projects/unclaimed'),
            ('POST', '/api/projects/import-folder'),
            ('POST', '/api/projects/unclaimed/{legacy_name}/import'),
        }),
    },
    {
        'id': 'sign_in_and_password',
        'title': 'Sign-in and password changes',
        'disposition': 'out of chat',
        'reason': 'Sign-in and password changes handle authentication secrets and must be completed on the Sign-in page, or on the Account page, outside chat.',
        'page': 'Sign-in page; Account page (/account)',
        'panel': None,
        'keywords': frozenset({
            'login',
            'logout',
            'password',
            'passwords',
            'sign',
            'signin',
        }),
        'routes': frozenset({
            ('GET', '/api/auth/account'),
            ('GET', '/api/auth/me'),
            ('POST', '/api/auth/change-password'),
            ('POST', '/api/auth/forgot-password'),
            ('POST', '/api/auth/login'),
            ('POST', '/api/auth/logout'),
            ('POST', '/api/auth/reset-password'),
            ('POST', '/api/auth/set-password'),
        }),
    },
    {
        'id': 'project_members',
        'title': 'Project sharing and membership',
        'disposition': 'unbuilt; owner to decide later',
        'reason': 'Sharing a project is not available from chat yet. Add or remove its members in the Workspace panel.',
        'page': 'Workspace panel, project members',
        'panel': 'workspace',
        'keywords': frozenset({
            'collaborator',
            'collaborators',
            'colleague',
            'colleagues',
            'member',
            'members',
            'share',
            'shared',
            'sharing',
        }),
        'routes': frozenset({
            ('GET', '/api/auth/org-members'),
            ('GET', '/api/projects/{name}/members'),
            ('PUT', '/api/projects/{name}/members'),
        }),
    },
    {
        'id': 'assistant_keys_and_profiles',
        'title': 'Assistant API credentials and profile settings',
        'disposition': 'out of chat',
        'reason': 'API credentials and profile editing handle secrets and stay in Settings. Chat can switch an existing profile, but cannot reveal or edit its credentials.',
        'page': 'Settings panel',
        'panel': 'settings',
        'keywords': frozenset({
            'api',
            'apikey',
            'reveal',
            'secret',
            'secrets',
        }),
        'routes': frozenset({
            ('DELETE', '/api/chat/settings/api-key'),
            ('DELETE', '/api/chat/settings/llm/profiles/{profile_id}'),
            ('DELETE', '/api/chat/settings/llm/profiles/{profile_id}/key'),
            ('GET', '/api/chat/settings/api-key'),
            ('GET', '/api/chat/settings/llm'),
            ('GET', '/api/chat/settings/mcp/servers'),
            ('PUT', '/api/chat/settings/mcp/servers/{server_id}'),
            ('DELETE', '/api/chat/settings/mcp/servers/{server_id}'),
            ('POST', '/api/chat/settings/mcp/servers/{server_id}/test'),
            ('PUT', '/api/chat/settings/mcp/servers/{server_id}/keys/{key_name}'),
            ('DELETE', '/api/chat/settings/mcp/servers/{server_id}/keys/{key_name}'),
            ('GET', '/api/local-settings'),
            ('POST', '/api/chat/settings/llm/profiles/{profile_id}/test'),
            ('POST', '/api/local-settings/reveal-log'),
            ('PUT', '/api/chat/settings/api-key'),
            ('PUT', '/api/chat/settings/llm/profiles/{profile_id}'),
            ('PUT', '/api/chat/settings/llm/profiles/{profile_id}/key'),
            ('POST', '/api/chat/settings/llm/roles'),
            ('PUT', '/api/local-settings/anthropic-key'),
        }),
    },
    {
        'id': 'assistant_access_rule',
        'title': 'Chat access restrictions',
        'disposition': 'out of chat',
        'reason': 'Chat cannot change its own access restrictions. Review and edit your personal access rule in the Chat panel access settings.',
        'page': 'Chat panel, access settings',
        'panel': 'chat',
        'keywords': frozenset({
            'autoapprove',
            'permission',
            'permissions',
            'readonly',
            'restriction',
            'restrictions',
        }),
        'routes': frozenset({
            ('PUT', '/api/chat/restrictions'),
        }),
    },
    {
        'id': 'solve_queue_instance_controls',
        'title': 'Pause or resume the solve queue',
        'disposition': 'out of chat',
        'reason': 'Pausing or resuming the whole solve queue affects the instance and needs super-admin access. Use the Solve queue panel; chat can pause its own goal.',
        'page': 'Solve queue panel',
        'panel': 'solveQueue',
        'keywords': frozenset({
            'halt',
            'pause',
            'paused',
            'unpause',
        }),
        'routes': frozenset({
            ('POST', '/api/simulation/queue/pause'),
            ('POST', '/api/simulation/queue/resume'),
        }),
    },
    {
        'id': 'map_layout_and_sites',
        'title': 'Map layout and site thumbnails',
        'disposition': 'manual',
        'reason': 'Arrange thumbnails and map geometry in Map. Chat can geocode a place, read and replace the site document and fetch a site\'s context, but map layout and thumbnails are manual operations.',
        'page': 'Map',
        'panel': 'map',
        'keywords': frozenset({
            'layout',
            'thumbnail',
            'thumbnails',
        }),
        'routes': frozenset({
            ('DELETE', '/api/projects/{name}/sites/{site_id}/context'),
            ('GET', '/api/geocode/status'),
            ('GET', '/api/projects/{name}/map_layout'),
            ('GET', '/api/projects/{name}/sites/{site_id}/thumbnail'),
            ('PUT', '/api/projects/{name}/map_layout'),
            ('PUT', '/api/projects/{name}/sites/{site_id}/thumbnail'),
        }),
    },
    {
        'id': 'accept_assumed_defaults',
        'title': 'Keep all assumed defaults',
        'disposition': 'unbuilt',
        'reason': 'Confirming every assumed default at once is not available from chat yet. Use Keep all defaults on the Assumptions card of the section in Guided.',
        'page': 'Guided sections',
        'panel': None,
        'keywords': frozenset({
            'assumptions',
            'defaults',
        }),
        'routes': frozenset({
            ('POST', '/api/projects/{name}/flow/ack-many'),
        }),
    },
    {
        'id': 'intent_comparison',
        'title': 'Design intent comparison',
        'disposition': 'unbuilt',
        'reason': 'The design intent comparison (AS-10) runs two to five sizing loops and is not available from chat yet. Start it from the Intent comparison section of the Grid study tab.',
        'page': 'Grid study',
        'panel': None,
        'keywords': frozenset({
            'intent',
            'intents',
        }),
        'routes': frozenset({
            ('GET', '/api/projects/{name}/intent-comparison'),
            ('POST', '/api/projects/{name}/intent-comparison'),
            ('POST', '/api/projects/{name}/intent-comparison/abort'),
            ('POST', '/api/projects/{name}/intent-comparison/choose'),
            ('GET', '/api/projects/{name}/intent-comparison/defaults'),
        }),
    },
    {
        'id': 'dc_backup',
        'title': 'Data-centre backup: battery in place of gensets',
        'disposition': 'unbuilt',
        'reason': 'The data-centre backup setting, its outage proof, cost delta and storage reserve revenue are not available from chat yet. Set and assess it in the Backup section of the Grid study tab.',
        'page': 'Grid study',
        'panel': None,
        'keywords': frozenset({
            'backup',
            'genset',
        }),
        'routes': frozenset({
            ('PUT', '/api/campus-electrical/{name}/dc-backup'),
            ('POST', '/api/campus-electrical/{name}/dc-backup/assess'),
            ('GET', '/api/results/reserves'),
        }),
    },
    {
        'id': 'dc_architecture',
        'title': 'Data-centre power architecture comparison',
        'disposition': 'unbuilt',
        'reason': 'The data-centre power-architecture comparison (AC, MV UPS, 800 VDC, solid-state transformer) is not available from chat yet. Run it in the Power architecture section of the Grid study tab.',
        'page': 'Grid study',
        'panel': None,
        'keywords': frozenset({
            'architecture',
            'vdc',
            'sst',
            'transformer',
        }),
        'routes': frozenset({
            ('POST', '/api/campus-electrical/{name}/dc-architecture/compare'),
        }),
    },
    {
        # Owner decision DC25-POINTER-1: chat points to the Plan vs operation
        # card; no typed read tool.
        'id': 'dc_operational_gap',
        'title': 'Plan-vs-operation gap of the operational run',
        'disposition': 'manual',
        'reason': 'The gap between the operational (rolling) run and the full-horizon dispatch on the same sizes is not available from chat. Open Results › Summary: the Plan vs operation card shows it.',
        'page': 'Results › Summary',
        'panel': 'results',
        'keywords': frozenset({
            'foresight',
            'lookahead',
        }),
        'routes': frozenset({
            ('GET', '/api/results/operational_gap'),
        }),
    },
    {
        # ui-modern 03: the strip is a screen layout over figures chat already
        # reads (get_results cost_breakdown and lost_load, the checked answers).
        'id': 'results_headline_strip',
        'title': 'Results headline strip',
        'disposition': 'manual',
        'reason': "The Results headline strip's own card list is not read from chat. Chat reads its figures one by one and compares a case with its base on other measures. Open Results › Summary to see the strip.",
        'page': 'Results › Summary',
        'panel': 'results',
        # 'headline' alone is in six tool descriptions (compare-runs headline
        # KPIs, …) and 'strip' alone in the chat file strip's: `matches` also
        # needs `_asks_about_the_strip`.
        'keywords': frozenset({
            'strip',
        }),
        'routes': frozenset({
            ('GET', '/api/results/headline_kpis'),
        }),
    },
    {
        'id': 'site_scene',
        'title': 'Site 3D: legacy Site adoption',
        'disposition': 'unbuilt',
        'reason': 'Chat reads and changes 3D site buildings and reads the 3D results. Adopting a Site saved before Site 3D stays in Site 3D for now.',
        'page': 'Site 3D',
        'panel': 'map',
        'keywords': frozenset({
            'scene',
        }),
        'routes': frozenset({
            ('POST', '/api/projects/{name}/sites/{site_id}/scene/adopt'),
        }),
    },
    {
        'id': 'site_scene_export',
        'title': 'Exporting the 3D site for Blender',
        'disposition': 'manual',
        'reason': 'Exporting the 3D site downloads a file (a 3D model file and a manifest) to your computer. Use "Export for Blender" on the Site canvas.',
        'page': 'Site 3D',
        'panel': 'map',
        'keywords': frozenset({
            'blender',
            'glb',
        }),
        'routes': frozenset({
            ('POST', '/api/projects/{name}/sites/{site_id}/scene/exports'),
        }),
    },
    {
        'id': 'site_scene_blender_worker',
        'title': 'Blender scene output (.blend)',
        'disposition': 'unbuilt',
        'reason': 'A .blend made by Blender runs only where an administrator set up the Blender container; not from chat. To open the site in Blender yourself, use "Export for Blender" on the Site canvas.',
        'page': 'Site 3D',
        'panel': 'map',
        'keywords': frozenset({
            'blend',
        }),
        'routes': frozenset({
            ('POST', '/api/projects/{name}/sites/{site_id}/scene/blender-jobs'),
            ('GET', '/api/projects/{name}/sites/{site_id}/scene/artifacts/{artifact_id}'),
        }),
    },
    {
        'id': 'library_uploads_and_tariff_edit',
        'title': 'Library series sent as JSON values',
        'disposition': 'manual',
        'reason': 'A series sent as JSON values is entered in the Commercial library. From chat, upload a file and import it with import_library_series or import_meter_data.',
        'page': 'Commercial library',
        'panel': 'library',
        'keywords': frozenset({
            'json',
        }),
        'routes': frozenset({
            ('POST', '/api/library/series'),
        }),
    },
    {
        'id': 'report_chart_snapshots',
        'title': 'Saving a chart for the report',
        'disposition': 'manual',
        'reason': 'Only you can pin a chart you are looking at in Results for the report, list the pinned ones or remove one. Use "Add to report" on the chart; chat reports never carry saved charts.',
        'page': 'Results (chart "Add to report")',
        'panel': 'results',
        'keywords': frozenset({
            'pin',
            'pinned',
        }),
        'routes': frozenset({
            ('DELETE', '/api/projects/{name}/report-charts/{chart_id}'),
            ('GET', '/api/projects/{name}/report-charts'),
            ('GET', '/api/projects/{name}/report-charts/{chart_id}.png'),
            ('POST', '/api/projects/{name}/report-charts'),
        }),
    },
    {
        'id': 'power_trace_spectrum',
        'title': 'Power-trace spectrum and smoothing-tier split',
        'disposition': 'unbuilt',
        'reason': 'Reading a power trace into a PSD, f_c and the smoothing-tier split is not available from chat or a screen yet; it is an API route for now.',
        'page': 'API: POST /api/spectrum/trace',
        'panel': None,
        'keywords': frozenset({
            'psd',
            'spectrum',
        }),
        'routes': frozenset({
            ('POST', '/api/network/spectrum/tier_split'),
            ('POST', '/api/spectrum/trace'),
        }),
    },    {
        'id': 'report_comment_revisions',
        'title': 'Report comments and comment revisions',
        'disposition': 'out of chat',
        'reason': ('Report comments are written and withdrawn in the report viewer on the Reports page, '
                   'and a run drafts fixes for them from its run card. The assistant cannot read or write them.'),
        'page': 'Reports',
        'panel': None,
        'keywords': frozenset({
            'comment',
            'comments',
        }),
        'routes': frozenset({
            ('GET', '/api/projects/{name}/reports/{report_id}/comments'),
            ('POST', '/api/projects/{name}/reports/{report_id}/comments'),
            ('POST', '/api/projects/{name}/reports/{report_id}/comments/{comment_id}/address'),
            ('POST', '/api/projects/{name}/reports/{report_id}/comments/{comment_id}/withdraw'),
        }),
    },
    {
        'id': 'memory_page_edits',
        'title': 'Editing, retiring or sharing saved memory',
        'disposition': 'out of chat',
        'reason': ('The assistant only proposes memory (on a card you decide) and reads it. Editing, '
                   'retiring, restoring and sharing items with your organisation are done on the '
                   'Memory page.'),
        'page': 'Memory page (account menu)',
        'panel': None,
        'keywords': frozenset({'forget', 'unremember', 'memories'}),
        'routes': frozenset({
            ('POST', '/api/memory/dismissals'),
            ('PATCH', '/api/memory/items/{item_id}'),
            ('POST', '/api/memory/items/{item_id}/{action}'),
            ('GET', '/api/memory/items/{item_id}/versions'),
        }),
    },
    {
        'id': 'memory_dream_review',
        'title': 'Reviewing your recent work for lessons',
        'disposition': 'out of chat',
        'reason': ('A review of your past chats and runs proposes lessons for you to confirm. It is '
                   'started, and its proposals confirmed one by one, on the Memory page, so it never '
                   'runs from inside a chat turn.'),
        'page': 'Memory page (account menu)',
        'panel': None,
        'keywords': frozenset({'dream', 'lessons', 'consolidate'}),
        'routes': frozenset({
            ('GET', '/api/memory/dream'),
            ('POST', '/api/memory/dream'),
            ('GET', '/api/memory/dream/settings'),
            ('PUT', '/api/memory/dream/settings'),
        }),
    },
    {
        'id': 'memory_parameter_suggestions',
        'title': 'Saving a field value for reuse, or applying a saved one',
        'disposition': 'out of chat',
        'reason': ('Save a value with the Save for reuse button beside its field. A saved value is '
                   'applied only when you pick its chip beside the same field and approve the card. '
                   'The assistant never applies one.'),
        'page': 'Asset card (Properties)',
        'panel': None,
        # 'saved' and 'reuse' alone are in project, scenario and snapshot asks:
        # `matches` also needs `_asks_for_a_saved_value` (GK B N4).
        'keywords': frozenset({'reusable', 'chip', 'chips', 'saved', 'save', 'reuse', 'remember', 'keep', 'store'}),
        'routes': frozenset({
            ('GET', '/api/memory/suggestions'),
            ('POST', '/api/memory/parameters'),
            ('POST', '/api/memory/suggestions/{item_id}/preview'),
            ('POST', '/api/network/memory_parameter/apply'),
        }),
    },
)

NOTE = ("not_via_chat lists features you cannot do from chat. Tell the user the reason and the page; "
        "if panel is set you may open it with ui_open_panel. Do not look for another tool or an API for them.")

# A new entry or refusal goal arrives as a fragment instead of a row above
# (RETRO-FRAG-1): `not_via_chat.d/<branch>.json`, format in that folder's
# README. Entries keep their order: the rows above, then `not_via_chat.json`,
# then each fragment in file-name order; `matches` breaks ties by that order. A
# malformed fragment, or one naming an id already declared, fails the import.
ENTRIES_FILE = Path(__file__).with_name('not_via_chat.json')
PYTHON_ENTRIES = NOT_VIA_CHAT
_ENTRY_KEYS = {'id', 'title', 'disposition', 'reason', 'page', 'panel', 'keywords', 'routes'}


def _entry(raw) -> dict:
    if not (isinstance(raw, dict) and set(raw) == _ENTRY_KEYS):
        raise ValueError(f'an entry has exactly the keys {sorted(_ENTRY_KEYS)}')
    texts = ('id', 'title', 'reason', 'page')
    if not all(isinstance(raw[k], str) and raw[k] for k in texts) or raw['disposition'] not in DISPOSITIONS:
        raise ValueError(f'{texts} are text and disposition is one of {DISPOSITIONS}')
    if raw['panel'] is not None and not isinstance(raw['panel'], str):
        raise ValueError('panel is null or a panel id')
    if not (isinstance(raw['keywords'], list) and raw['keywords'] and all(isinstance(k, str) for k in raw['keywords'])):
        raise ValueError('keywords is a non-empty list of words')
    if not (isinstance(raw['routes'], list) and raw['routes']
            and all(isinstance(r, list) and len(r) == 2 and all(isinstance(x, str) for x in r) for r in raw['routes'])):
        raise ValueError('routes is a non-empty list of ["METHOD", "/api/path"] pairs')
    return {**raw, 'keywords': frozenset(raw['keywords']), 'routes': frozenset(map(tuple, raw['routes']))}


def load_entries(base: Path = ENTRIES_FILE) -> tuple[dict, ...]:
    """NOT_VIA_CHAT: the rows above, then the JSON base's and the fragments' entries."""
    return tuple(extend_items(PYTHON_ENTRIES, base, 'entries', convert=_entry))


def load_goals(base: Path = ENTRIES_FILE) -> dict[str, str]:
    """Refusal goals the fragments pin to their entry (`tests/test_registry_fragments.py` asks each)."""
    ids = {e['id'] for e in load_entries(base)}

    def goal(text, entry_id):
        if entry_id not in ids:
            raise ValueError(f'names no entry: {entry_id!r}')  # repr-ok: names a JSON key in a CI/import error
        return text, entry_id
    return extend({}, base, 'goals', goal)


NOT_VIA_CHAT = load_entries()


# A saved field value. Three asks reach it:
# - a chip, or a value made "reusable";
# - using one ("saved"/"reuse" with a value or a field), unless the saved thing is a
#   scenario, run, snapshot, tariff or project;
# - keeping one: "save" or "remember" with a value or a field AND words that say the
#   value is kept for reuse: "later", "elsewhere", "reuse", or "next/another/other"
#   with "project" or "time". A bare "again", "next", "other" or "another" is
#   ordinary workflow ("solve again", "the next one", "another carrier"), and an ask
#   that also names a table, network, report or results stores that, not a value
#   (GK B N2). "Store" is a component, "keep" a constraint ("keep the capacity under
#   50 MW"), and "future" and "use ... again" describe model time, so none of them
#   counts (GK B N2 of 46).
_SAVED_VALUE_NAMES = frozenset({'reusable', 'chip', 'chips'})
_USE_WORDS = frozenset({'saved', 'reuse'})
_VALUE_WORDS = frozenset({
    'value', 'values', 'parameter', 'parameters', 'efficiency', 'capex', 'opex',
    'cost', 'costs', 'price', 'prices', 'capacity', 'lifetime',
})
_SAVED_ELSEWHERE = frozenset({
    'scenario', 'scenarios', 'run', 'runs', 'snapshot', 'snapshots', 'tariff',
    'tariffs', 'project', 'projects',
})
_KEEP_VERBS = frozenset({'save', 'remember'})
# Phrases that say a value is kept for reuse. Single words cannot: "later" and
# "next time" are also model time and plain workflow.
_REUSE_PHRASE = re.compile(
    r'\b(?:for (?:later|next time)|for (?:my |the |our )?(?:next|another|other|future) projects?'
    r'|to reuse|so i can (?:reuse|use (?:it|this|that) again)|as (?:a|the) default)\b')
# "Store" is a component, so it counts only as the opening verb, with a project or default phrase.
_STORE_PHRASE = re.compile(
    r'\b(?:for (?:my |the |our )?(?:next|another|other|future) projects?|as (?:a|the) default)\b')
_KEPT_ELSEWHERE = (_SAVED_ELSEWHERE - {'project', 'projects'}) | {
    'table', 'tables', 'network', 'networks', 'report', 'reports', 'result', 'results',
    'csv', 'chart', 'charts', 'series', 'file', 'files',
}


def _asks_for_a_saved_value(words: set[str], goal: str = '') -> bool:
    if words & _SAVED_VALUE_NAMES:
        return True
    if not words & _VALUE_WORDS:
        return False
    if words & _USE_WORDS and not words & _SAVED_ELSEWHERE:
        return True
    if words & _KEPT_ELSEWHERE:
        return False
    text = ' '.join(re.findall(r'[a-z0-9]+', goal.lower()))
    if words & (_KEEP_VERBS | {'keep'}):
        return bool(_REUSE_PHRASE.search(text))
    return text.startswith('store ') and bool(_STORE_PHRASE.search(text))


# The headline strip entry answers only what the strip itself owns: what it
# shows, why a card is missing, adding or hiding a card. Exporting, reporting
# or comparing the same figures is a chat tool's job and must not be refused.
_STRIP_NAMES = frozenset({'headline', 'kpi', 'kpis'})
_STRIP_ASKS = frozenset({'why', 'what', 'which', 'read', 'add', 'hide'})
# A destination or an action that puts the figures elsewhere: a tool does that.
_STRIP_ELSEWHERE = frozenset({
    'report', 'export', 'exported', 'excel', 'word', 'csv', 'pdf', 'workbook', 'document', 'bundle',
    'save', 'download', 'compared',
})


def _asks_about_the_strip(words: set[str]) -> bool:
    return bool(words & _STRIP_NAMES and words & _STRIP_ASKS and not words & _STRIP_ELSEWHERE)



# The import range-flag entry owns `implausible`; `range` and `flags` alone also
# mean a snapshot, cost or p_nom range and feature flags (GK B2 (8) N1 on #2083).
_RANGE_FLAG_PAIRS = frozenset({'out', 'outside', 'beyond', 'flag', 'flags', 'flagged'})


def _asks_about_range_flags(words: set[str]) -> bool:
    return 'implausible' in words or ('range' in words and bool(words & _RANGE_FLAG_PAIRS))


# project-io 05 S3 (GK B R8): chat explains a preview's gaps (read_import_preview),
# so a model-file noun alone is not this entry: the ask must also be to import.
_IMPORT_ASKS = frozenset({'import', 'imports', 'importing', 'load', 'convert', 'bring', 'open', 'create'})


# A question about what an import did or will do ("why did my PLEXOS import leave
# the relay unmapped?", "explain what importing this model will drop") is the
# preview tool's, not a request to import, even with an import word in it. The
# question's form decides (GK B R8 on #2664): an imperative ("Import this PLEXOS
# model and show me a preview") or a how-to ("How do I import ...") stays an ask.
_IMPORT_EXPLAIN_LEADS = frozenset({'why', 'explain'})
# `what`/`which` also lead how-tos ("What do I click to import ..."), so they
# exempt only a question about what the import drops or leaves out.
_IMPORT_ASK_LEADS = frozenset({'what', 'which'})
_IMPORT_EXPLAINS = frozenset({
    'drop', 'drops', 'dropped', 'carry', 'carried', 'leave', 'leaves', 'left', 'unmapped', 'gap',
    'gaps', 'missing', 'skipped', 'warning', 'warnings', 'mean', 'means', 'assumed',
})


def _asks_to_import_a_model(words: set[str], goal: str) -> bool:
    if not words & _IMPORT_ASKS:
        return False
    lead = re.findall(r'[a-z0-9]+', goal.lower())[0]
    if lead in _IMPORT_EXPLAIN_LEADS:
        return False
    return not (lead in _IMPORT_ASK_LEADS and words & _IMPORT_EXPLAINS)


# The ENTSO-E switch entry answers only when the ENTSO-E fetch is the OBJECT of a switch ask (LG-22),
# matched as a phrase on the goal: "turn off ENTSO-E", "disable ENTSO-E fetching", "suspend ENTSOE",
# "the ENTSO-E kill switch". A price ask with a second clause ("fetch ENTSO-E prices and switch my
# tariff to them", "stop using the ENTSOE prices") is the Library entry's, not a switch ask.
_ENTSOE = r'entso-?e'
_DET = r'(?:the\s+|my\s+|our\s+|all\s+)?'
# What may follow ENTSO-E in a switch ask (not what may not): a fetch noun, the end of the clause, or
# for/in/on/across plus an org or instance noun. "disable ENTSO-E prices" and "turn off the ENTSO-E
# import tariff on the grid link" edit the model, they do not switch the fetch.
_FETCH = r'(?:(?:day[- ]?ahead\s+)?(?:prices?\s+|data\s+)?(?:fetch(?:es|ing)?|downloads?))'
_END = (r'(?=\s*(?:$|[.,;:!?)]|(?:for|in|on|across|at)\s+'
        r'(?:the\s+(?:whole\s+)?|my\s+|our\s+|this\s+|all\s+|every\s*)?'
        r'(?:org\w*|instance|deployment|everyone|one|users?|workspace|company)\b))')
_OBJECT = rf'{_ENTSOE}(?:\s+{_FETCH}\b|{_END})'
_ENTSOE_SWITCH_PHRASE = re.compile(
    rf'\b(?:turn|switch)\s+(?:on|off)\s+{_DET}{_OBJECT}'
    rf'|\b(?:enable|disable|suspend|stop|block|pause|kill)\s+{_DET}{_OBJECT}'
    rf'|\b(?:turn|switch)\s+{_DET}{_ENTSOE}\s+(?:{_FETCH}\s+)?(?:on|off)\b{_END}'
    rf'|\b{_ENTSOE}\s+(?:day-?ahead\s+)?(?:fetch\w*\s+)?(?:kill\s*switch|switch(?:es)?)\b')


def _asks_to_switch_entsoe(goal: str) -> bool:
    return bool(_ENTSOE_SWITCH_PHRASE.search(goal.lower()))


def _asks_for_a_report_variant(words: set[str]) -> bool:
    """A report ranked by NPV or IRR: the phrase "report variant", or a report word with a
    ranking word and NPV or IRR. "A variant of this scenario" or "ranked generators" is not."""
    report = bool(words & {'report', 'reports'})
    if report and words & {'variant', 'variants'}:
        return True
    return (report and bool(words & {'top', 'ranked', 'ranking', 'rank', 'greatest', 'highest', 'best'})
            and bool(words & {'npv', 'irr'}))


# The parameter guide entry answers only for a guide PAGE: finding a parameter or its
# catalogue entry is find_parameter's (expert-catalogue 05), so bare `catalogue` is not enough.
_GUIDE_PAGE_PHRASE = re.compile(r'\b(parameter|catalogue) guide\b|\bguide pages?\b|\bglossary\b|\bwiki\b')


def _asks_for_a_guide_page(goal: str) -> bool:
    return bool(_GUIDE_PAGE_PHRASE.search(' '.join(re.findall(r'[a-z0-9]+', goal.lower()))))


def matches(words: set[str], limit: int = 2, goal: str = '') -> list[dict]:
    """Keyword hits, ranked by count then declaration order; return public copies.

    A plan/goal pause is supported; do not describe it as an instance queue pause.
    As with the brief's omission of bare `resume`, this guidance is best effort.
    """
    ranked = []
    for index, entry in enumerate(NOT_VIA_CHAT):
        if (entry['id'] == 'solve_queue_instance_controls' and words & {'goal', 'task', 'plan'}
                and 'queue' not in words):
            continue
        if entry['id'] == 'report_chart_snapshots' and not words & {'chart', 'charts', 'graph', 'plot'}:
            continue  # bare `pin` also means "pin a bus or a capacity"
        if entry['id'] == 'memory_parameter_suggestions' and not _asks_for_a_saved_value(words, goal):
            continue
        if entry['id'] == 'results_headline_strip' and not _asks_about_the_strip(words):
            continue
        if entry['id'] == 'import_range_flags' and not _asks_about_range_flags(words):
            continue
        if entry['id'] == 'model_import' and not _asks_to_import_a_model(words, goal):
            continue
        if entry['id'] == 'entsoe_fetch_switches' and not _asks_to_switch_entsoe(goal):
            continue
        if entry['id'] == 'report_variants' and not _asks_for_a_report_variant(words):
            continue
        if entry['id'] == 'parameter_catalogue' and not _asks_for_a_guide_page(goal):
            continue
        if entry['id'] in {'library_shelves_read', 'library_years_and_regions'} and 'library' not in words:
            continue
        hits = len(words & entry['keywords'])
        if hits:
            ranked.append((-hits, index, entry))
    return [{key: e[key] for key in ('title', 'disposition', 'reason', 'page', 'panel')}
            for _, _, e in sorted(ranked)[:max(0, limit)]]

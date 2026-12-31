"""Declared unsupported operations augment discovery without granting permissions."""
import json
import re

import pytest

from harness.catalogue import SAFETY_PANEL_ENUM, TOOLS
from harness.session import ChatSession
from services import chat_tools
from tests.test_workflow_tools import helpers_state  # noqa: F401

MESSAGE = 'Create a user account for my colleague.'
PUBLIC = {'title', 'disposition', 'reason', 'page', 'panel'}
BANNED = set('create get list run project projects result results network component settings data file change set show load flow user key keys token code pdf address coordinates tariff tariffs upload uploads import series profile profiles resume'.split())


@pytest.fixture
def discovery(client):
    session = ChatSession()
    chat_tools.set_chat_session(session)
    return session


def test_oj46_goal_returns_the_admin_entry(discovery):
    out = chat_tools.find_capabilities(MESSAGE)
    assert out.get('not_via_chat'), out
    from services.not_via_chat import NOT_VIA_CHAT, NOTE

    assert out['not_via_chat'][0]['title'] == NOT_VIA_CHAT[0]['title']
    assert all(set(e) == PUBLIC for e in out['not_via_chat'])
    assert '/api/' not in json.dumps(out['not_via_chat'])
    assert out['not_via_chat_note'] == NOTE
    assert len(json.dumps(out)) <= 3800


def test_every_entry_is_well_formed():
    from services.not_via_chat import DISPOSITIONS, NOT_VIA_CHAT, NOTE

    ids = [e['id'] for e in NOT_VIA_CHAT]
    assert len(ids) == len(set(ids))
    assert not set(ids) & ({t['name'] for t in TOOLS} | set(chat_tools.DISPATCHERS))
    assert len(NOTE) <= 240
    for e in NOT_VIA_CHAT:
        assert e['disposition'] in DISPOSITIONS
        assert 0 < len(e['title']) <= 80 and 40 <= len(e['reason']) <= 200 and 0 < len(e['page']) <= 80
        assert e['panel'] is None or e['panel'] in SAFETY_PANEL_ENUM
        assert e['keywords'] and all(re.fullmatch('[a-z0-9]+', k) for k in e['keywords'])
        assert not e['keywords'] & BANNED
        assert e['routes'] and all(isinstance(r, tuple) and len(r) == 2 and r[0].isupper()
                                   and r[1].startswith('/api/') for r in e['routes'])


def test_the_issue_rows_are_declared():
    from services.not_via_chat import NOT_VIA_CHAT

    entries = {e['id']: e for e in NOT_VIA_CHAT}
    expected = {
        'admin_users_and_orgs': ('out of chat', None), 'legacy_project_import': ('out of chat', None),
        'memory_page_edits': ('out of chat', None), 'memory_dream_review': ('out of chat', None),
        'memory_parameter_suggestions': ('out of chat', None),
        'sign_in_and_password': ('out of chat', None),
        'project_members': ('unbuilt; owner to decide later', 'workspace'),
        'assistant_keys_and_profiles': ('out of chat', 'settings'), 'assistant_access_rule': ('out of chat', 'chat'),
        'solve_queue_instance_controls': ('out of chat', 'solveQueue'), 'map_layout_and_sites': ('manual', 'map'),
        'site_scene': ('unbuilt', 'map'),
        'project_grid_code_setting': ('unbuilt', None),
        'site_scene_export': ('manual', 'map'),
        'site_scene_blender_worker': ('unbuilt', 'map'),
        'accept_assumed_defaults': ('unbuilt', None),
        'intent_comparison': ('unbuilt', None),
        'dc_backup': ('unbuilt', None),
        'dc_architecture': ('unbuilt', None),
        'study_chain_data_request': ('unbuilt', None),
        'dc_operational_gap': ('manual', 'results'), 'results_headline_strip': ('manual', 'results'),
        'library_uploads_and_tariff_edit': ('manual', 'library'),
        'library_shelves_read': ('unbuilt', None),
        'library_years_and_regions': ('unbuilt', None),
        'power_trace_spectrum': ('unbuilt', None),
        'model_import': ('unbuilt', None),  # project-io 04; 05 S3 reads a preview (read_import_preview), never imports
        'parameter_catalogue': ('unbuilt', None),  # expert-catalogue 01a; the guide pages (find_parameter took the catalogue, 05)
        'import_range_flags': ('unbuilt', None),  # expert-catalogue 01a-3b (not_via_chat.d/)
        'report_comment_revisions': ('out of chat', None),  # 07g: the report viewer writes them
        'report_revision_drafts': ('out of chat', None),
        'report_chart_snapshots': ('manual', 'results'),
        'energization_timeline': ('unbuilt', None),  # DC review 06 (not_via_chat.d/)
        'equipment_schedule': ('manual', None),  # DC review 09b (not_via_chat.d/)
        'eh_study_why': ('unbuilt', None),  # guided-results 02a; a later slice adds the chat tool
        'entsoe_day_ahead_prices': ('manual', 'library'),  # SCU06 S1: spends the stored token
        'caiso_oasis_lmp_upload': ('manual', 'library'),  # LG-11 slice 2: the user's own file as the body; no screen yet (not_via_chat.d/)
        'table_tonne_unit_marks': ('manual', None),  # ui-modern 05f (not_via_chat.d/)
        'market_packs': ('manual', None),  # SCU06 K8a (not_via_chat.d/), SCU06-CHAT-1
        'campus_psse_bundle_download': ('manual', None),  # grid-compliance 23 (not_via_chat.d/)
        'campus_pack_results_upload': ('manual', None),  # grid-compliance 22 (not_via_chat.d/)
        'investment_case_sensitivities': ('manual', 'results'),  # business-case 20 (not_via_chat.d/)
        'ammonia_cost_per_tonne': ('unbuilt', None),  # guided-results 10 (not_via_chat.d/)
        'scenario_bundle': ('manual', 'scenarios'),  # DC chain 31 (not_via_chat.d/)
        'integrated_design_run': ('unbuilt', None),  # integrated design P0 (not_via_chat.d/)
        'integrated_design_take': ('unbuilt', None),  # integrated design 45 (not_via_chat.d/)
        'chain_feedback': ('unbuilt', None),  # DC 32 PR2 (not_via_chat.d/); the chat tool is PR3
        'campus_powerfactory_bundle_download': ('manual', None),  # grid-compliance 09 item 6 (not_via_chat.d/)
        'campus_control_settings_sheet_download': ('manual', None),  # DC 10a (not_via_chat.d/)
        'campus_background_harmonics': ('manual', None),  # grid-compliance 29 (not_via_chat.d/)
        'campus_tso_contingency_list': ('manual', None),  # grid-compliance 26 (not_via_chat.d/)
        'dc_load_after_creation': ('unbuilt', None),  # te 04 (not_via_chat.d/)
        'dc_cooling_plant_outputs': ('unbuilt', None),  # DC 13 S2a (not_via_chat.d/)
        'dc_load_inputs_read': ('unbuilt', None),  # DC COH 05a (not_via_chat.d/)
        'library_series_semantics_bind': ('unbuilt', None),  # LG-03 PR2 (not_via_chat.d/)
        'dc_load_smoothing_views': ('unbuilt', None),  # study-chain 09 (not_via_chat.d/)
        'dc_load_profile_generate': ('unbuilt', None),  # study-chain 06b (not_via_chat.d/)
        'admin_invite_link_revoke': ('out of chat', None),  # accounts-onboarding 02 (not_via_chat.d/)
        'assumed_values_network_wide': ('unbuilt', None),  # expert-catalogue 04c (not_via_chat.d/)
        'cover_the_loss_of_a_unit_result': ('unbuilt', None),  # DC chain 22 B (not_via_chat.d/); issue 22b
        'firm_power_after_a_unit_trip_result': ('unbuilt', None),  # DC chain 20 (a) (not_via_chat.d/); SCUC-CHAT-1
        'normal_and_emergency_events_result': ('unbuilt', None),  # DC chain 26 PR3 (not_via_chat.d/); SCUC-CHAT-1
        'stop_study_before_switch': ('out of chat', None),  # te 59 item 3 (not_via_chat.d/)
        'fmeca_workbook': ('manual', None),  # DC chain 38 (not_via_chat.d/): get_fmeca links it
        'live_lookup_admin': ('out of chat', None),  # SCU 05 L4 PR4c2 (not_via_chat.d/): plan §2
        'entsoe_fetch_switches': ('out of chat', None),  # LG-22 (not_via_chat.d/): the org and deployment switches
        'common_cause_groups': ('manual', 'results'),  # DC chain 72 (not_via_chat.d/); the Expert editor in the FMEA view
        'maintenance_windows': ('manual', 'results'),  # DC chain 72 PR 2a (not_via_chat.d/); the editor lands with PR 2c
        'dc_power_quality_check': ('unbuilt', None),  # DC chain 46b (not_via_chat.d/)
        'dc_power_quality_record': ('unbuilt', None),  # DC chain 46c (not_via_chat.d/)
        'library_update_available': ('unbuilt', None),  # SCU 05 PR2 (not_via_chat.d/)
        'integrated_design_goal': ('unbuilt', None),  # integrated design, goal page (not_via_chat.d/)
        'plant_unit_size': ('unbuilt', None),  # E4-56 (not_via_chat.d/)
        'project_report_activity': ('unbuilt', None),
    }
    assert 'grid_code_publish' not in entries  # GRIDCODE-CHAT-1: chat tools behind a card
    assert {k: (e['disposition'], e['panel']) for k, e in entries.items()} == expected
    assert entries['project_members']['reason'] == 'Sharing a project is not available from chat yet. Add or remove its members in the Workspace panel.'
    assert entries['solve_queue_instance_controls']['routes'] == frozenset({
        ('POST', '/api/simulation/queue/pause'), ('POST', '/api/simulation/queue/resume'),
    })
    assert 'series_file_upload' not in entries
    assert 'energization_per_period' not in entries  # template-e2e 02: set_energization_period
    # ui-modern 03 S3 (GK B S8): the strip's changes are not chat's comparison.
    assert 'compares a case with its base on other measures' in entries['results_headline_strip']['reason']


@pytest.mark.parametrize('goal,entry_id', [
    ('library values by region', 'library_years_and_regions'),
    ('library values over the years', 'library_years_and_regions'),
    ('Share this project with Anna', 'project_members'), ('Change my password', 'sign_in_and_password'),
    ('Set my Anthropic API key', 'assistant_keys_and_profiles'), ('Pause the solve queue', 'solve_queue_instance_controls'),
    ('Unpause the solve queue', 'solve_queue_instance_controls'),
    ('Resume the paused solve queue', 'solve_queue_instance_controls'), ('Replace the site thumbnail', 'map_layout_and_sites'),
    ('Make this capex reusable in my next project', 'memory_parameter_suggestions'),
    ('Apply my saved value to this generator', 'memory_parameter_suggestions'),
    ('Use my saved efficiency', 'memory_parameter_suggestions'),
    ('Reuse a parameter I saved', 'memory_parameter_suggestions'),
    ('Apply my saved lifetime', 'memory_parameter_suggestions'),
    ('Save this value for later', 'memory_parameter_suggestions'),
    ('Save the lifetime of this battery for my next project', 'memory_parameter_suggestions'),
    ('Save this capex so I can reuse it', 'memory_parameter_suggestions'),
    ('Save the efficiency for another project', 'memory_parameter_suggestions'),
    ('Remember this capex for later', 'memory_parameter_suggestions'),
    ('Remember this value for next time', 'memory_parameter_suggestions'),
    ('Save this capex so I can use it again', 'memory_parameter_suggestions'),
    ('Keep this value for next time', 'memory_parameter_suggestions'),
    ('Store this capex for future projects', 'memory_parameter_suggestions'),
    ('Save the capex as a default', 'memory_parameter_suggestions'),
    ('Save the capex to reuse', 'memory_parameter_suggestions'),
    ('Save the cost for my next project', 'memory_parameter_suggestions'),
    ('Save the capex for future projects', 'memory_parameter_suggestions'),
    ('Save this capex for later use', 'memory_parameter_suggestions'),
    ('Save this capex so I can use this again', 'memory_parameter_suggestions'),
    ('Read me the headline strip', 'results_headline_strip'), ('What is in the KPI strip', 'results_headline_strip'),
    ('Which KPIs are in the strip', 'results_headline_strip'),
    ('Why is the LCOE KPI not shown in the strip?', 'results_headline_strip'), ('Add a KPI to the strip', 'results_headline_strip'),
    ('Hide the headline strip', 'results_headline_strip'), ('What does the headline strip show?', 'results_headline_strip'),
    # BC 08b (GK B (54) D8): only the preset is out of chat.
])
def test_refusal_goals_find_their_entry(discovery, goal, entry_id):
    from services.not_via_chat import NOT_VIA_CHAT

    expected = next(e for e in NOT_VIA_CHAT if e['id'] == entry_id)
    assert chat_tools.find_capabilities(goal)['not_via_chat'][0]['title'] == expected['title']


@pytest.mark.parametrize('goal', [
    'show the yearly costs', 'compare regional prices', 'yearly cash flow',
    'shelf life of the battery',
    'get_component_schema', 'run the simulation', 'show the load flow results', 'parameter changes chart delivery',
    # Business case 14 (GK B (56) B7): the preset is a chat tool now (apply_business_case_preset).
    'Apply the business case preset', 'Fill the business case from the template preset',
    'Change the storage cost to 150', 'Read the capex from this PDF datasheet', 'Set the coordinates of bus 3',
    'What are the key cost drivers', 'Add a user-defined carrier', 'Attach the TOU tariff to the grid connection',
    'Import a URDB tariff', 'List the tariffs in the library', 'Upload this CSV as the load profile',
    'Set the load profile from the uploaded file', 'Resume my task', 'Resume the plan',
    'Switch to my OpenAI profile', 'Switch to my Anthropic profile', 'Pause my goal', 'Pause the plan',
    'Extract the grid code from this PDF', 'Geocode the site address',
    'Pin the slack bus to bus 3', 'Pin the battery capacity at 50 MW', 'Which pinned settings does the scenario use',
    'List my saved snapshots', 'Reuse the last run settings', 'Any suggestion for the battery size', 'Save the project', 'Saved project list', 'Show saved scenarios',
    'Reuse my saved scenario parameters', 'Show saved scenario costs', 'What did the last saved run cost',
    'Compare capacity with the saved snapshot', 'Reuse the price from the saved tariff',
    'Set the capacity to 50 MW and save', 'Save my changes to the capex', 'Save the cost table as csv',
    'Export costs and save the report', 'Save results with prices', 'Save the price series I uploaded',
    'Save the scenario costs for later', 'Save this run with its prices and solve again',
    'Show my saved charts', 'Save the report for later',
    'Size the store capacity for our next project', 'Use the cost as the default for the hydrogen store',
    "Use this store's capex as a default when I add stores", 'Set the capex as a default for the next project', 'Save the capacity and check the next time step', 'Save the cost and solve it later',
    'Remember the price rises later in the year', 'Remember that the capex is lower in another project',
    'Save the price and solve again', 'Save the price again',
    'Set capacity to 50 and save, then do the next one', 'Save the capacity, then try another carrier',
    'Save the network and costs for later', 'Save the cost table for later', 'Save the other values',
    'Keep the capacity at 50 MW', 'Keep the cost for the next run',
    'Add a store and set its capacity for future years', 'Increase the store capacity next time step',
    'Store the hydrogen at a lower cost later in the year',
    'Store the excess energy for later use and lower the cost',
    'Keep the capacity under 50 MW for future years', 'Keep the price fixed and use it again',
    'Remember to use the price again in the next solve', 'Save the capacity for future years',
    # ui-modern 03 (GK B F3): 'headline' and 'strip' each belong to real tools.
    'Headline KPIs for run A vs run B', 'Show the investment case headlines', 'List the files in the chat file strip',
    'Export the headline results to the file strip', 'Compare headline KPIs of run A and run B and export to the file strip',
    'Put the KPI report in the file strip',
    # GK B R1: export, report, compare and the verb "strip" are chat tools' work.
    'Export the headline strip to Excel', 'Export the KPI strip', 'Download the KPI strip as CSV',
    'Put the headline strip in the report', 'Add the headline strip KPIs to the Word report',
    'Compare the headline strip of two runs', 'Compare the KPI strip of run A and run B',
    'Strip the headline from the report', 'Strip KPI names of units in the export', 'Save the KPI strip to my files',
    'Add the KPI strip to the export', 'What is in the chat file strip',
    # GK B C1: destinations and actions that put the figures elsewhere.
    'Add the headline strip to the Excel workbook', 'Add the KPI strip to the Word document',
    'Add the headline strip to the exported bundle', 'Read the headline strip and save it as CSV',
    'What is the KPI strip showing for system cost compared with the last run?',
    # One word each, so no word of the set is carried by another.
    'Add the KPI strip to Excel', 'Add the KPI strip to the workbook', 'Add the headline strip to Word',
    'Add the KPI strip to the document', 'Add the KPI strip to the bundle', 'Which KPIs in the strip were exported',
    'Add the KPI strip as CSV', 'Which strip KPIs can I save', 'Add the KPI strip to the PDF',
    'Which strip KPIs can I download', 'Add the KPI strip to the report',
    # BC 08a (GK B (54) D3): EBITDA and break-even asked of the investment case are its tools'.
    'what is the island breakeven in the investment case', 'show ebitda by year from the investment case',
    'export the investment case workbook with the ebitda rows',
    # The guard, one part each: "business as usual" is a scenario; no case noun; no ask.
    'What is the business as usual case?', 'Show the business-as-usual case results',
    'change the business as usual case demand', 'Show the BAU business case',
    'Run the business hours report', 'the business case for adding a battery',
    # BC 08b (GK B (54) D8): the business case's tools answer these, so no refusal.
    'show the business case for adding a battery', 'Run the business case',
    'Edit the business case lines', 'What is the break-even price in the business case?',
    # The guard re-pinned, one part each: BAU only; no case noun; no preset word.
    'Apply the business as usual case preset', 'Apply the business preset',
    'Show the business case',
    # BC 16: the line table's options are a chat read now (get_business_case, detail options).
    'Which units can a business case line take?', 'What checks does the business case table show?',
])
def test_ordinary_goals_get_no_refusal(discovery, goal):
    assert 'not_via_chat' not in chat_tools.find_capabilities(goal)


def test_entries_never_become_discovered_tools(discovery):
    from services.not_via_chat import NOT_VIA_CHAT

    out = chat_tools.find_capabilities(MESSAGE)
    assert discovery.discovered_tools == tuple(i['name'] for i in out['items'])
    assert set(discovery.discovered_tools) <= {t['name'] for t in TOOLS}
    assert not set(discovery.discovered_tools) & {e[k] for e in NOT_VIA_CHAT for k in ('id', 'title')}


def test_entries_never_displace_a_tool(discovery, monkeypatch):
    from services import not_via_chat

    before = {n: chat_tools.find_capabilities(MESSAGE, limit=n) for n in (3, 8)}
    monkeypatch.setattr(not_via_chat, 'NOT_VIA_CHAT', ())
    for n, out in before.items():
        without = chat_tools.find_capabilities(MESSAGE, limit=n)
        assert out['items'] == without['items']
        assert len(json.dumps(out)) <= 3800 and len(json.dumps(without)) <= 3800
    assert 'not_via_chat' in before[3]


def test_overview_is_unchanged(discovery, monkeypatch):
    from services import not_via_chat

    before = chat_tools.find_capabilities(overview=True)
    monkeypatch.setattr(not_via_chat, 'NOT_VIA_CHAT', ())
    assert before == chat_tools.find_capabilities(overview=True)
    assert 'not_via_chat' not in before


def test_matching_is_bounded_ranked_and_returns_detached_public_records():
    from services.not_via_chat import NOT_VIA_CHAT, matches

    out = matches({'account', 'colleague'})
    assert out[0]['title'] == NOT_VIA_CHAT[0]['title']
    assert len(out) <= 2 and matches({'account'}, limit=0) == []
    out[0]['reason'] = 'changed by a caller'
    assert matches({'account'})[0]['reason'] != 'changed by a caller'


def test_saved_report_charts_are_human_only_and_found_by_their_goal(discovery):
    from services.not_via_chat import NOT_VIA_CHAT

    entry = next(e for e in NOT_VIA_CHAT if e['id'] == 'report_chart_snapshots')
    assert entry['disposition'] == 'manual'
    assert {('POST', '/api/projects/{name}/report-charts'),
            ('DELETE', '/api/projects/{name}/report-charts/{chart_id}')} <= entry['routes']
    out = chat_tools.find_capabilities('Pin this chart for the report.')
    assert [e['title'] for e in out.get('not_via_chat', [])][:1] == [entry['title']]


def test_a_real_chart_pin_phrase_is_still_refused(discovery):
    out = chat_tools.find_capabilities('Which charts are pinned to the report?')
    assert out['not_via_chat'][0]['title'] == 'Saving a chart for the report'


_RANGE_FLAGS_TITLE = 'Out-of-range values in a network'


@pytest.mark.parametrize('goal', [
    'Set the snapshot range to January.',
    'What is the range of marginal costs?',
    'Set p_nom range for the wind farm.',
    'Change the investment period range.',
    'Turn on the feature flags.',
])
def test_range_or_flags_alone_does_not_refuse(discovery, goal):
    out = chat_tools.find_capabilities(goal)
    assert _RANGE_FLAGS_TITLE not in [e['title'] for e in out.get('not_via_chat', [])]


@pytest.mark.parametrize('goal', [
    'Which values in my network are out of range?',
    'Show the range flags from my import.',
    'List the implausible values in the network.',
    'Is any generator outside its range?',
])
def test_a_real_out_of_range_ask_is_refused(discovery, goal):
    out = chat_tools.find_capabilities(goal)
    assert [e['title'] for e in out.get('not_via_chat', [])][:1] == [_RANGE_FLAGS_TITLE]


_GUIDE_PAGES_TITLE = 'Parameter guide pages'


@pytest.mark.parametrize('goal', [
    'Search the parameter catalogue for capacity.',
    'Find the catalogue entry for marginal cost.',
    'Which catalogue parameter sets the battery size?',
    'Guide me through setting the capacity.',
])
def test_finding_a_parameter_is_not_refused_as_a_guide_page(discovery, goal):
    # find_parameter answers these (expert-catalogue 05).
    out = chat_tools.find_capabilities(goal)
    assert _GUIDE_PAGES_TITLE not in [e['title'] for e in out.get('not_via_chat', [])]


@pytest.mark.parametrize('goal', [
    'Open the parameter guide for capacity.',
    'Show me the guide page for asset types.',
    'Open the catalogue guide on functions.',
    'Where is the glossary?',
])
def test_a_guide_page_ask_is_refused(discovery, goal):
    out = chat_tools.find_capabilities(goal)
    assert _GUIDE_PAGES_TITLE in [e['title'] for e in out.get('not_via_chat', [])]


# project-io 05 S3 (R8): the model-import entry needs an ask to import; its guard
# touches no other entry, with or without an import word in the goal.
@pytest.mark.parametrize('goal,entry_id', [
    ('Import my PLEXOS model', 'model_import'), ('Load my PSS/E case into a project', 'model_import'),
    ('Create a user account for my colleague', 'admin_users_and_orgs'),
    ('Open the solve queue and pause it', 'solve_queue_instance_controls'),
    ('Pause the solve queue', 'solve_queue_instance_controls'),
])
def test_the_model_import_guard_touches_no_other_entry(discovery, goal, entry_id):
    from services.not_via_chat import NOT_VIA_CHAT

    expected = next(e for e in NOT_VIA_CHAT if e['id'] == entry_id)
    assert chat_tools.find_capabilities(goal)['not_via_chat'][0]['title'] == expected['title']


@pytest.mark.parametrize('goal', [
    'Explain the PLEXOS gaps', 'What did my PSS/E preview not carry?',
    # GK B R8 on #2664: an import word in a question about the import is not an ask to import.
    'Why did my PLEXOS import leave the relay unmapped?', 'Explain what importing this PLEXOS model will drop',
])
def test_a_model_file_noun_alone_is_not_refused(discovery, goal):
    assert 'not_via_chat' not in chat_tools.find_capabilities(goal)


def test_a_model_noun_with_neither_an_import_nor_an_explain_word_is_not_the_import_refusal(discovery):
    out = chat_tools.find_capabilities('Compare my PLEXOS and PowerFactory models')
    assert 'Model import (PSS/E, PowerFactory, PLEXOS)' not in [e['title'] for e in out.get('not_via_chat', [])]


@pytest.mark.parametrize('goal, hit', [
    ('What is the fastest way to import my PLEXOS model?', True),
    ('Which button imports my PSS/E case?', True),
    ('What will importing my PLEXOS model leave unmapped?', False),
    ('Why does importing my PLEXOS model take so long?', False),
    ('Import my PLEXOS model even if it has warnings', True),
])
def test_a_what_lead_exempts_only_a_question_about_what_the_import_leaves_out(discovery, goal, hit):
    # GK B R8 on #2664: what/which also lead how-tos; only an explain word makes them explain asks.
    titles = [e['title'] for e in chat_tools.find_capabilities(goal).get('not_via_chat', [])]
    assert ('Model import (PSS/E, PowerFactory, PLEXOS)' in titles) is hit


SWITCH_TITLE = 'Turn the ENTSO-E day-ahead fetch on or off for an organization or the instance'


# LG-22: the ENTSO-E switch entry answers a switch ask about ENTSO-E, never a price ask.
@pytest.mark.parametrize('goal', [
    'Fetch the ENTSOE day-ahead prices for DE-LU 2024',
    'Use the dayahead prices as my import tariff',
    'Get entsoe prices for Germany',
    'switch my import tariff to ENTSO-E prices',
    'stop using the ENTSOE prices',
    'use ENTSO-E prices and turn off the battery',
    'fetch ENTSO-E prices and switch my import tariff to them',
    'fetch the ENTSO-E day-ahead prices for 2024 and turn off the battery',
    'fetch ENTSOE prices for Germany, then switch off the diesel generator',
    'stop using the fetched ENTSO-E prices',
    'switch my tariff to the fetched ENTSO-E prices',
    'suspend the battery and use ENTSO-E prices',
    'disable ENTSO-E prices and use a flat tariff',
    'stop the ENTSO-E prices from overwriting my tariff',
    'turn off ENTSO-E prices in the import tariff',
    'disable the ENTSO-E tariff',
    'turn off the ENTSO-E price series on the grid link',
    'turn off the ENTSO-E import tariff on the grid link',
    'disable the ENTSO-E grid tariff',
    'enable ENTSO-E spot prices',
    'turn off the ENTSO-E hourly prices',
    'disable ENTSO-E 2024 prices',
    'switch on ENTSO-E day-ahead market prices for my import link',
    'turn off ENTSOE as the price source for my grid link',
    'switch ENTSO-E on for the import price',
])
def test_a_price_ask_does_not_get_the_entsoe_switch_entry(discovery, goal):
    titles = [e['title'] for e in chat_tools.find_capabilities(goal).get('not_via_chat', [])]
    assert SWITCH_TITLE not in titles, titles


@pytest.mark.parametrize('goal', [
    'Fetch the ENTSOE day-ahead prices for DE-LU 2024',
    'fetch ENTSOE prices and switch my import tariff to them',
    'fetch the ENTSOE day-ahead prices for 2024 and turn off the battery',
    'fetch ENTSOE prices for Germany, then switch off the diesel generator',
])
def test_the_entsoe_fetch_ask_still_gets_the_library_entry(discovery, goal):
    out = chat_tools.find_capabilities(goal)
    assert 'ENTSO-E day-ahead prices' in [e['title'] for e in out['not_via_chat']]


@pytest.mark.parametrize('goal', [
    'turn off the ENTSOE fetch for my organization',
    'disable ENTSO-E fetching for everyone',
    'suspend ENTSOE for the whole instance',
    'turn on the ENTSO-E fetch',
    'enable ENTSO-E fetching for my organization',
    'turn off ENTSO-E',
    'turn off the ENTSO-E price fetch for my organization',
    'turn the ENTSO-E fetch off',
    'turn ENTSO-E off for my organization',
])
def test_a_switch_ask_gets_the_entsoe_switch_entry(discovery, goal):
    out = chat_tools.find_capabilities(goal)
    assert SWITCH_TITLE in [e['title'] for e in out['not_via_chat']], out

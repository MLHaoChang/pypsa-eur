"""
A campus declares its plant (GC-04e): a study run from the app on a campus
whose ``pcc.plant`` names its grid-following converter and PoC transformer
writes PSS/E packs with REPCA1, one psspy script per test-battery case and,
when the project's store holds a model set frozen from this campus, its
citation. A campus without the key writes the bundles a plain
``psse_campus`` call writes, whatever the store holds.

The drafted island campus has one grid-following converter, ``PV``
(``gfl_qu``), behind ``GRID_IMPORT``, the transformer at the PCC ``GRID``.
"""

import hashlib
import json

import pytest

import yaml

from gridspine.schema.model_set import manifest
from services import campus_electrical_service as ce
from services.grid_compliance import model_sets as store
from services.grid_compliance import tracker
from tests import test_campus_electrical_service as _ces
from tests.test_campus_island_hours_run import _island_campus, _run
from tests.test_campus_island_tables import _sidecar
from tests.test_campus_psse_bundles import _tree

hub, user_and_db = _ces.hub, _ces.user_and_db

#: The test battery's psspy scripts (``gridspine.handoff.test_battery``), one per case.
SCRIPTS = [
    "run_f_ramp_skmax_xrmax_down.py",
    "run_f_ramp_skmax_xrmax_up.py",
    "run_f_step_skmax_xrmax_down.py",
    "run_f_step_skmax_xrmax_up.py",
    "run_fault_1ph_skmax_xrmax_v000.py",
    "run_fault_1ph_skmax_xrmax_v020.py",
    "run_fault_1ph_skmax_xrmax_v050.py",
    "run_fault_1ph_skmax_xrmin_v000.py",
    "run_fault_1ph_skmax_xrmin_v020.py",
    "run_fault_1ph_skmax_xrmin_v050.py",
    "run_fault_1ph_skmin_xrmax_v000.py",
    "run_fault_1ph_skmin_xrmax_v020.py",
    "run_fault_1ph_skmin_xrmax_v050.py",
    "run_fault_1ph_skmin_xrmin_v000.py",
    "run_fault_1ph_skmin_xrmin_v020.py",
    "run_fault_1ph_skmin_xrmin_v050.py",
    "run_fault_3ph_skmax_xrmax_v000.py",
    "run_fault_3ph_skmax_xrmax_v020.py",
    "run_fault_3ph_skmax_xrmax_v050.py",
    "run_fault_3ph_skmax_xrmin_v000.py",
    "run_fault_3ph_skmax_xrmin_v020.py",
    "run_fault_3ph_skmax_xrmin_v050.py",
    "run_fault_3ph_skmin_xrmax_v000.py",
    "run_fault_3ph_skmin_xrmax_v020.py",
    "run_fault_3ph_skmin_xrmax_v050.py",
    "run_fault_3ph_skmin_xrmin_v000.py",
    "run_fault_3ph_skmin_xrmin_v020.py",
    "run_fault_3ph_skmin_xrmin_v050.py",
    "run_flat_skmax_xrmax.py",
    "run_flat_skmax_xrmin.py",
    "run_flat_skmin_xrmax.py",
    "run_flat_skmin_xrmin.py",
    "run_p_step_skmax_xrmax_down.py",
    "run_p_step_skmax_xrmax_up.py",
    "run_p_step_skmax_xrmin_down.py",
    "run_p_step_skmax_xrmin_up.py",
    "run_p_step_skmin_xrmax_down.py",
    "run_p_step_skmin_xrmax_up.py",
    "run_p_step_skmin_xrmin_down.py",
    "run_p_step_skmin_xrmin_up.py",
    "run_phase_jump_skmin_xrmin_down.py",
    "run_phase_jump_skmin_xrmin_up.py",
    "run_q_step_skmax_xrmax_down.py",
    "run_q_step_skmax_xrmax_up.py",
    "run_q_step_skmax_xrmin_down.py",
    "run_q_step_skmax_xrmin_up.py",
    "run_q_step_skmin_xrmax_down.py",
    "run_q_step_skmin_xrmax_up.py",
    "run_q_step_skmin_xrmin_down.py",
    "run_q_step_skmin_xrmin_up.py",
    "run_v_step_skmax_xrmax_down.py",
    "run_v_step_skmax_xrmax_up.py",
    "run_v_step_skmax_xrmin_down.py",
    "run_v_step_skmax_xrmin_up.py",
    "run_v_step_skmin_xrmax_down.py",
    "run_v_step_skmin_xrmax_up.py",
    "run_v_step_skmin_xrmin_down.py",
    "run_v_step_skmin_xrmin_up.py",
]


#: PV (machine 1 on MV, bus 2): one REPCA1 measuring GRID_IMPORT from MV (bus 2) to the PCC GRID (bus 1).
REPCA1 = ["     2 'REPCA1' '1 '     1     2     1  '1 '     0     1     1"]

#: Every file the study's PSS/E step writes for this campus without the key, sha256,
#: recorded from master ec8adcc4 (before GC-04e), and its status file (GK A2 G11). DC 10 re-recorded
#: each hour's README.md, emt/README.md and both manifests, and added emt/converter_controls.csv.
#: DC 48 re-recorded each hour's README.md and manifest.json and added model_assignment.csv.
#: DC 48 PR2 re-recorded each hour's README.md, manifest.json and model_assignment.csv and added
#: dc_load_models.csv.
#: DC 50 PR-1 (e8d47f36) re-recorded each hour's emt/README.md, emt/to_be_supplied.csv and both manifests, and
#: added emt/network/ and emt/build_network.py.
#: G2 (load model by load kind) re-recorded each hour's README.md, manifest.json and model_assignment.csv and
#: dropped dc_load_models.csv: this campus states no load kind.
#: The running-genset rule (#3124) added six assumption lines to each hour's README.md.
#: The source words of the campus file (E7-07) re-recorded converters, plant_units, transformers and thevenin_set in
#: each hour's emt/ and both manifests: what the draft takes from the project or calculates no longer reads "assumed".
#: The island UPS and settling rules (#3199) added two.
#: The island battery rules (#3212) added two, put the discharge loss in the UPS line and what E3 leaves out in its line.
#: The island dead-bus start (#3215) added two and reworded one.
MASTER_SHA256 = {
    "UNNAMED_NETW_p2030_h5/model_assignment.csv": "2708299b93c6cb914c2a1af66151457935e1c6f41f3dfdd10b9e36274891f5a3",
    "UNNAMED_NETW_p2030_h1/model_assignment.csv": "2708299b93c6cb914c2a1af66151457935e1c6f41f3dfdd10b9e36274891f5a3",
    "UNNAMED_NETW_p2030_h0/model_assignment.csv": "2708299b93c6cb914c2a1af66151457935e1c6f41f3dfdd10b9e36274891f5a3",
    "UNNAMED_NETW_p2030_h0/README.md": "be9122eb4f945aa09f5f9278c2bc9e605313d0b3046ed57c9f7132724c6cda3e",
    "UNNAMED_NETW_p2030_h0/UNNAMED_NETW_p2030_h0.dyr": "11551cb9deed2dca9b8800341399ba52cab501a23343a61c4e975f4c7daed879",
    "UNNAMED_NETW_p2030_h0/UNNAMED_NETW_p2030_h0.raw": "9148dfd4bcf1562d419fba89141d329328f59047c69c946e7c79c6410d533d62",
    "UNNAMED_NETW_p2030_h0/emt/README.md": "cd14300d258b1d1ac00ae11fe248127da0dab598046e1811d0841b2c37f584bd",
    "UNNAMED_NETW_p2030_h0/emt/RSCAD_NOTES.md": "be12376e26799425ed992cfa063df31874849a655a581168f6fe4b1aabf3c46f",
    "UNNAMED_NETW_p2030_h0/emt/cables.csv": "d2c20d83b0228d054da8741268bf5297957c7b3543ef543b0de598672a4769f3",
    "UNNAMED_NETW_p2030_h0/emt/converter_controls.csv": "4171cfe407d9563b15753f2c711c1b65c02c5ec9827278734e014a6a8ba14488",
    "UNNAMED_NETW_p2030_h0/emt/converters.csv": "8f275eb595fa1755cbe4e386d4d29fd0e15ca07d8515426986d91b74eb200fa2",
    "UNNAMED_NETW_p2030_h0/emt/earthing_transformers.csv": "c37f283c8998522b5f445ef65a77a0820cb8db13c1b7c9a8569053748f2cb051",
    "UNNAMED_NETW_p2030_h0/emt/filters.csv": "dea3c8e1b304894569137c8b04bdeed1163c841bbab0b2a3c1d8076b3b0c885d",
    "UNNAMED_NETW_p2030_h0/emt/gensets.csv": "d56df2fa9b2650b10043b9361fa3a96ae5bc1790105570463daa6096c00dae2e",
    "UNNAMED_NETW_p2030_h0/emt/insulation.csv": "edcafc0ac35fd83ba7ab685ad96536b36fa9f9533a4a35776a84c9c23a271d89",
    "UNNAMED_NETW_p2030_h0/emt/manifest.json": "bf64fb712a71f31138683285459f1cfc239456e7c185deb224c1bea894bf77b7",
    "UNNAMED_NETW_p2030_h0/emt/plant_units.csv": "d3e5f1d86867779d6e645887c6b97c86b194240249cd99c64cd0ac8ef038573b",
    "UNNAMED_NETW_p2030_h0/emt/protection_relays.csv": "8146034b47da26b89b6e1dc7b7417c18cec06ca47301fa815b86a56be9330cc5",
    "UNNAMED_NETW_p2030_h0/emt/thevenin_set.csv": "d8016ab4ee1276a214573710d2a99af350214d6a5c3eea85c51b21888e391346",
    "UNNAMED_NETW_p2030_h0/emt/thevenin_set.json": "ce9efaa2a263516018e0491e1369c24c2e33b30f8bfebf4cef96febf0eeaf1fb",
    "UNNAMED_NETW_p2030_h0/emt/thevenin_stages.csv": "1e9832e79f241af39ed5aef29ca60e4742ac046e4a7b2cb74939adc322b7008a",
    "UNNAMED_NETW_p2030_h0/emt/to_be_supplied.csv": "e66e62b943e1985b4e54ca4e69e35b5566ce978408fc78d35452e88d523b38e9",
    "UNNAMED_NETW_p2030_h0/emt/transformers.csv": "616565e901c154a519af417e396ebd57b6a86b2a4f24e9abb79dbe47e8020031",
    "UNNAMED_NETW_p2030_h0/gfm_models.csv": "2991199a9f96927b8a5014210c4f2b98b2341c7a9eb981ade9d7d29cd75e2624",
    "UNNAMED_NETW_p2030_h0/manifest.json": "6397b6b8750cb0cfbd263261ef5c4740a53abbb0000f3ba51d43c830cbea950f",
    "UNNAMED_NETW_p2030_h0/psse_v35/README.md": "b89e9d223af6fd4a4ab0405b22b525cf52d68b630ffa49b76cb679b0aa8d073c",
    "UNNAMED_NETW_p2030_h0/psse_v35/UNNAMED_NETW_p2030_h0.con": "673d594c6080082bdb96f1760efb85d0f890d0adcfe6c86369e198d7239220f1",
    "UNNAMED_NETW_p2030_h0/psse_v35/UNNAMED_NETW_p2030_h0.conmap.csv": "50a458ea1fce870c49910d8f06a6bed9e83f561586222049bb95c8dc6cd89a39",
    "UNNAMED_NETW_p2030_h0/psse_v35/UNNAMED_NETW_p2030_h0.dyr": "391b8bad2909304de3a3608c9330356030bdfeac94d866da8d8422a2f57b22ab",
    "UNNAMED_NETW_p2030_h0/psse_v35/UNNAMED_NETW_p2030_h0.mon": "919bd3668f0ae9dad850c9ffe65d3d901f8eb256abd78b4240533187276322d2",
    "UNNAMED_NETW_p2030_h0/psse_v35/UNNAMED_NETW_p2030_h0.raw": "ab9b0a8e0cc9926a8c04c77fca5ce241018c6e5a014aa4afc163fdc7f82be501",
    "UNNAMED_NETW_p2030_h0/psse_v35/UNNAMED_NETW_p2030_h0.seq": "e00786a9775f15f1b97a5aaf584c9e877be0e291985c37301cb148c016256184",
    "UNNAMED_NETW_p2030_h0/psse_v35/UNNAMED_NETW_p2030_h0.sub": "723fb87c92a186e6a0e78dd08f54e44e41f01f2a446eb54161cc8d3b595139b4",
    "UNNAMED_NETW_p2030_h0/psse_v35/manifest.json": "39af3db7cb2be54df3b2c3173c1af951aaba2dea84a5e5d4e9baf4a53f633431",
    "UNNAMED_NETW_p2030_h1/README.md": "7a55a0d68cb4aa0ec54ddcbd3b62b53c186aaae66179c63876800c62c7460725",
    "UNNAMED_NETW_p2030_h1/UNNAMED_NETW_p2030_h1.dyr": "11551cb9deed2dca9b8800341399ba52cab501a23343a61c4e975f4c7daed879",
    "UNNAMED_NETW_p2030_h1/UNNAMED_NETW_p2030_h1.raw": "dc7d1160a72fd4f5760d097de0590e23c6d44fbfa944fb22aecfd1812c9adf0d",
    "UNNAMED_NETW_p2030_h1/emt/README.md": "cd14300d258b1d1ac00ae11fe248127da0dab598046e1811d0841b2c37f584bd",
    "UNNAMED_NETW_p2030_h1/emt/RSCAD_NOTES.md": "be12376e26799425ed992cfa063df31874849a655a581168f6fe4b1aabf3c46f",
    "UNNAMED_NETW_p2030_h1/emt/cables.csv": "d2c20d83b0228d054da8741268bf5297957c7b3543ef543b0de598672a4769f3",
    "UNNAMED_NETW_p2030_h1/emt/converter_controls.csv": "4171cfe407d9563b15753f2c711c1b65c02c5ec9827278734e014a6a8ba14488",
    "UNNAMED_NETW_p2030_h1/emt/converters.csv": "8f275eb595fa1755cbe4e386d4d29fd0e15ca07d8515426986d91b74eb200fa2",
    "UNNAMED_NETW_p2030_h1/emt/earthing_transformers.csv": "c37f283c8998522b5f445ef65a77a0820cb8db13c1b7c9a8569053748f2cb051",
    "UNNAMED_NETW_p2030_h1/emt/filters.csv": "dea3c8e1b304894569137c8b04bdeed1163c841bbab0b2a3c1d8076b3b0c885d",
    "UNNAMED_NETW_p2030_h1/emt/gensets.csv": "d56df2fa9b2650b10043b9361fa3a96ae5bc1790105570463daa6096c00dae2e",
    "UNNAMED_NETW_p2030_h1/emt/insulation.csv": "edcafc0ac35fd83ba7ab685ad96536b36fa9f9533a4a35776a84c9c23a271d89",
    "UNNAMED_NETW_p2030_h1/emt/manifest.json": "a3b02b5994f8970529693e9e36e53b3a2780c3245d73153ec16c2e7310e0e0c0",
    "UNNAMED_NETW_p2030_h1/emt/plant_units.csv": "d3e5f1d86867779d6e645887c6b97c86b194240249cd99c64cd0ac8ef038573b",
    "UNNAMED_NETW_p2030_h1/emt/protection_relays.csv": "8146034b47da26b89b6e1dc7b7417c18cec06ca47301fa815b86a56be9330cc5",
    "UNNAMED_NETW_p2030_h1/emt/thevenin_set.csv": "d8016ab4ee1276a214573710d2a99af350214d6a5c3eea85c51b21888e391346",
    "UNNAMED_NETW_p2030_h1/emt/thevenin_set.json": "ce9efaa2a263516018e0491e1369c24c2e33b30f8bfebf4cef96febf0eeaf1fb",
    "UNNAMED_NETW_p2030_h1/emt/thevenin_stages.csv": "1e9832e79f241af39ed5aef29ca60e4742ac046e4a7b2cb74939adc322b7008a",
    "UNNAMED_NETW_p2030_h1/emt/to_be_supplied.csv": "e66e62b943e1985b4e54ca4e69e35b5566ce978408fc78d35452e88d523b38e9",
    "UNNAMED_NETW_p2030_h1/emt/transformers.csv": "616565e901c154a519af417e396ebd57b6a86b2a4f24e9abb79dbe47e8020031",
    "UNNAMED_NETW_p2030_h1/gfm_models.csv": "2991199a9f96927b8a5014210c4f2b98b2341c7a9eb981ade9d7d29cd75e2624",
    "UNNAMED_NETW_p2030_h1/manifest.json": "5183f75debb1874abe2b550f5d485b6d5da914561931403f5b400ba761fc831d",
    "UNNAMED_NETW_p2030_h1/psse_v35/README.md": "ea43ea873264ee86db736d2b36587c1a0d27909030778c7bc1ffa518156e365b",
    "UNNAMED_NETW_p2030_h1/psse_v35/UNNAMED_NETW_p2030_h1.con": "d6e879abc07f187306e922aa2f02c36cbdf7a044bbea2101a1672ed25e507157",
    "UNNAMED_NETW_p2030_h1/psse_v35/UNNAMED_NETW_p2030_h1.conmap.csv": "50a458ea1fce870c49910d8f06a6bed9e83f561586222049bb95c8dc6cd89a39",
    "UNNAMED_NETW_p2030_h1/psse_v35/UNNAMED_NETW_p2030_h1.dyr": "391b8bad2909304de3a3608c9330356030bdfeac94d866da8d8422a2f57b22ab",
    "UNNAMED_NETW_p2030_h1/psse_v35/UNNAMED_NETW_p2030_h1.mon": "919bd3668f0ae9dad850c9ffe65d3d901f8eb256abd78b4240533187276322d2",
    "UNNAMED_NETW_p2030_h1/psse_v35/UNNAMED_NETW_p2030_h1.raw": "24c02218f641e3e617dd9b364f3fcb0181836c22b91c322f623ae34cb4dd5eaa",
    "UNNAMED_NETW_p2030_h1/psse_v35/UNNAMED_NETW_p2030_h1.seq": "e00786a9775f15f1b97a5aaf584c9e877be0e291985c37301cb148c016256184",
    "UNNAMED_NETW_p2030_h1/psse_v35/UNNAMED_NETW_p2030_h1.sub": "723fb87c92a186e6a0e78dd08f54e44e41f01f2a446eb54161cc8d3b595139b4",
    "UNNAMED_NETW_p2030_h1/psse_v35/manifest.json": "7778d7f43c2d764c5b6f7a4f771c597b55b7e9523d947c44ac62c5580ed05f7f",
    "UNNAMED_NETW_p2030_h5/README.md": "207b2e94031f7f541e537359eae77273b46e33c28821ca6e208c62921c5ad5f2",
    "UNNAMED_NETW_p2030_h5/UNNAMED_NETW_p2030_h5.dyr": "11551cb9deed2dca9b8800341399ba52cab501a23343a61c4e975f4c7daed879",
    "UNNAMED_NETW_p2030_h5/UNNAMED_NETW_p2030_h5.raw": "a7d41253a2b346137d380a37b92bc1c5c5220ec3805513b77e9ee4b1a42686f4",
    "UNNAMED_NETW_p2030_h5/emt/README.md": "cd14300d258b1d1ac00ae11fe248127da0dab598046e1811d0841b2c37f584bd",
    "UNNAMED_NETW_p2030_h5/emt/RSCAD_NOTES.md": "be12376e26799425ed992cfa063df31874849a655a581168f6fe4b1aabf3c46f",
    "UNNAMED_NETW_p2030_h5/emt/cables.csv": "d2c20d83b0228d054da8741268bf5297957c7b3543ef543b0de598672a4769f3",
    "UNNAMED_NETW_p2030_h5/emt/converter_controls.csv": "4171cfe407d9563b15753f2c711c1b65c02c5ec9827278734e014a6a8ba14488",
    "UNNAMED_NETW_p2030_h5/emt/converters.csv": "8f275eb595fa1755cbe4e386d4d29fd0e15ca07d8515426986d91b74eb200fa2",
    "UNNAMED_NETW_p2030_h5/emt/earthing_transformers.csv": "c37f283c8998522b5f445ef65a77a0820cb8db13c1b7c9a8569053748f2cb051",
    "UNNAMED_NETW_p2030_h5/emt/filters.csv": "dea3c8e1b304894569137c8b04bdeed1163c841bbab0b2a3c1d8076b3b0c885d",
    "UNNAMED_NETW_p2030_h5/emt/gensets.csv": "d56df2fa9b2650b10043b9361fa3a96ae5bc1790105570463daa6096c00dae2e",
    "UNNAMED_NETW_p2030_h5/emt/insulation.csv": "edcafc0ac35fd83ba7ab685ad96536b36fa9f9533a4a35776a84c9c23a271d89",
    "UNNAMED_NETW_p2030_h5/emt/manifest.json": "933edfd0887b6be82b3d497b6d1962263162290ef281bc6962f9b8cdb2044824",
    "UNNAMED_NETW_p2030_h5/emt/plant_units.csv": "d3e5f1d86867779d6e645887c6b97c86b194240249cd99c64cd0ac8ef038573b",
    "UNNAMED_NETW_p2030_h5/emt/protection_relays.csv": "8146034b47da26b89b6e1dc7b7417c18cec06ca47301fa815b86a56be9330cc5",
    "UNNAMED_NETW_p2030_h5/emt/thevenin_set.csv": "d8016ab4ee1276a214573710d2a99af350214d6a5c3eea85c51b21888e391346",
    "UNNAMED_NETW_p2030_h5/emt/thevenin_set.json": "ce9efaa2a263516018e0491e1369c24c2e33b30f8bfebf4cef96febf0eeaf1fb",
    "UNNAMED_NETW_p2030_h5/emt/thevenin_stages.csv": "1e9832e79f241af39ed5aef29ca60e4742ac046e4a7b2cb74939adc322b7008a",
    "UNNAMED_NETW_p2030_h5/emt/to_be_supplied.csv": "e66e62b943e1985b4e54ca4e69e35b5566ce978408fc78d35452e88d523b38e9",
    "UNNAMED_NETW_p2030_h5/emt/transformers.csv": "616565e901c154a519af417e396ebd57b6a86b2a4f24e9abb79dbe47e8020031",
    "UNNAMED_NETW_p2030_h5/gfm_models.csv": "2991199a9f96927b8a5014210c4f2b98b2341c7a9eb981ade9d7d29cd75e2624",
    "UNNAMED_NETW_p2030_h5/manifest.json": "f9175ab39a4633d8b0f75017fc4d6e36c39a9884f6d60a2500a3cb8e32b8afaf",
    "UNNAMED_NETW_p2030_h5/psse_v35/README.md": "06c5cc92208c8228c363ecab3f9f6124fb049f4e18063d717bf3cc850e26f568",
    "UNNAMED_NETW_p2030_h5/psse_v35/UNNAMED_NETW_p2030_h5.con": "678494c6845f76e12333b428033e54cb054175ecd7bd323b215f323541135be2",
    "UNNAMED_NETW_p2030_h5/psse_v35/UNNAMED_NETW_p2030_h5.conmap.csv": "50a458ea1fce870c49910d8f06a6bed9e83f561586222049bb95c8dc6cd89a39",
    "UNNAMED_NETW_p2030_h5/psse_v35/UNNAMED_NETW_p2030_h5.dyr": "391b8bad2909304de3a3608c9330356030bdfeac94d866da8d8422a2f57b22ab",
    "UNNAMED_NETW_p2030_h5/psse_v35/UNNAMED_NETW_p2030_h5.mon": "919bd3668f0ae9dad850c9ffe65d3d901f8eb256abd78b4240533187276322d2",
    "UNNAMED_NETW_p2030_h5/psse_v35/UNNAMED_NETW_p2030_h5.raw": "075d4550a465e669a1a9bb3e607b4d745eb42c27c038e2e2f02be2c8d517a7ec",
    "UNNAMED_NETW_p2030_h5/psse_v35/UNNAMED_NETW_p2030_h5.seq": "e00786a9775f15f1b97a5aaf584c9e877be0e291985c37301cb148c016256184",
    "UNNAMED_NETW_p2030_h5/psse_v35/UNNAMED_NETW_p2030_h5.sub": "723fb87c92a186e6a0e78dd08f54e44e41f01f2a446eb54161cc8d3b595139b4",
    "UNNAMED_NETW_p2030_h5/psse_v35/manifest.json": "2aef9b1533c97369b1b14ed1c02f281a69ce175637d9fe10f403664b431e7ba2",
    "UNNAMED_NETW_p2030_h0/emt/build_network.py": "8f3ab0b009e72a19489ce1070914d81096eef673fc60fd75dc0b828d8f8b9f6c",
    "UNNAMED_NETW_p2030_h0/emt/network/branches.csv": "3d69bd8fa960ca9f7b7efc6245837e39fff557f05286112b6ad4c7427b88a29a",
    "UNNAMED_NETW_p2030_h0/emt/network/buses.csv": "525affba78541ba7ff739f7ef0ad885c5f867a3952e84b6fd39054c2b0b7133a",
    "UNNAMED_NETW_p2030_h0/emt/network/excluded.csv": "2345bad40461424ae965ad91b7501a531900bf260b646c88ecbef21478330d3e",
    "UNNAMED_NETW_p2030_h0/emt/network/injections.csv": "c6f93d5b8f0441503294852a0bc643f5187259fb7bc3bfa3bb78edeaebdb48c3",
    "UNNAMED_NETW_p2030_h0/emt/network/shunts.csv": "a4ac00c367698ba2e29fb1ff614b3e2c1c124ac012ca0ae6a6f30548ff88f276",
    "UNNAMED_NETW_p2030_h1/emt/build_network.py": "8f3ab0b009e72a19489ce1070914d81096eef673fc60fd75dc0b828d8f8b9f6c",
    "UNNAMED_NETW_p2030_h1/emt/network/branches.csv": "3d69bd8fa960ca9f7b7efc6245837e39fff557f05286112b6ad4c7427b88a29a",
    "UNNAMED_NETW_p2030_h1/emt/network/buses.csv": "525affba78541ba7ff739f7ef0ad885c5f867a3952e84b6fd39054c2b0b7133a",
    "UNNAMED_NETW_p2030_h1/emt/network/excluded.csv": "2345bad40461424ae965ad91b7501a531900bf260b646c88ecbef21478330d3e",
    "UNNAMED_NETW_p2030_h1/emt/network/injections.csv": "9d19d1ec4e547f3efd43cd24286e59d645cc02fcb6a61d31424e6bedd20d2a05",
    "UNNAMED_NETW_p2030_h1/emt/network/shunts.csv": "a4ac00c367698ba2e29fb1ff614b3e2c1c124ac012ca0ae6a6f30548ff88f276",
    "UNNAMED_NETW_p2030_h5/emt/build_network.py": "8f3ab0b009e72a19489ce1070914d81096eef673fc60fd75dc0b828d8f8b9f6c",
    "UNNAMED_NETW_p2030_h5/emt/network/branches.csv": "3d69bd8fa960ca9f7b7efc6245837e39fff557f05286112b6ad4c7427b88a29a",
    "UNNAMED_NETW_p2030_h5/emt/network/buses.csv": "525affba78541ba7ff739f7ef0ad885c5f867a3952e84b6fd39054c2b0b7133a",
    "UNNAMED_NETW_p2030_h5/emt/network/excluded.csv": "2345bad40461424ae965ad91b7501a531900bf260b646c88ecbef21478330d3e",
    "UNNAMED_NETW_p2030_h5/emt/network/injections.csv": "08f612736373fe77d81bc9ede0d7c3707aafacddde1007ca14cefdbaae7b061b",
    "UNNAMED_NETW_p2030_h5/emt/network/shunts.csv": "a4ac00c367698ba2e29fb1ff614b3e2c1c124ac012ca0ae6a6f30548ff88f276",
}
MASTER_STATUS = '{"bundles": ["UNNAMED_NETW_p2030_h0", "UNNAMED_NETW_p2030_h1", "UNNAMED_NETW_p2030_h5"]}'


def _campus_file(project):
    return ce.campus_dir(project) / ce.CAMPUS_FILE


def _declare(project, plant=None):
    path = _campus_file(project)
    spec = yaml.safe_load(path.read_text())
    spec["campus"]["pcc"]["plant"] = plant or {
        "unit": "PV",
        "transformer": "GRID_IMPORT",
    }
    ce.save_campus(project, yaml.safe_dump(spec, sort_keys=False))
    return spec


def _frozen(project, code="04"):
    """The tracker's freeze (GC-04e): the campus input as a GC-01 model set, stored."""
    from services import grid_code_setting

    grid_code_setting.put(
        project, "sagc_assumed"
    )  # GRID-04: the chain is in force under SAGC/TRGC
    frozen = tracker.freeze(project, code)["freeze"]
    return store.read(
        tracker.model_sets_dir(project) / f"{frozen['model_set_id']}.json"
    )


def _status(run):
    return json.loads((run / ce.PSSE_STATUS_FILE).read_text())


def _packs(run):
    status = _status(run)
    assert status["bundles"], "the island campus has island hours"
    return [(name, run / "psse" / name / "psse_v35") for name in status["bundles"]]


def test_a_declared_plant_and_its_frozen_model_set_reach_every_pack(hub):
    _sidecar(hub)
    _island_campus(hub)
    _declare(hub)
    ms = _frozen(hub)
    run = _run(hub)
    status = _status(run)
    assert {k: status[k] for k in ("plant", "model_set")} == {
        "plant": "PV",
        "model_set": ms.model_set_id,
    }
    assert "model_set_note" not in status
    packs = _packs(run)
    assert len(packs) >= 1
    for name, pack in packs:
        m = json.loads((pack / "manifest.json").read_text())
        dyr = (pack / f"{name}.dyr").read_text().splitlines()
        assert [ln for ln in dyr if "'REPCA1'" in ln] == REPCA1
        assert sorted(p.name for p in pack.glob("run_*.py")) == SCRIPTS
        assert m["model_set"] == manifest(ms, "detailed")
        assert (
            m["plant_controller_not_written"] is None
            and m["scripts_not_written"] is None
        )


def test_without_a_frozen_model_set_the_packs_hold_the_plant_and_say_why_nothing_is_cited(
    hub,
):
    _sidecar(hub)
    _island_campus(hub)
    _declare(hub)
    run = _run(hub)
    status = _status(run)
    assert (status["plant"], status["model_set"], status["model_set_note"]) == (
        "PV",
        None,
        ce.PSSE_NOT_CITED,
    )
    for name, pack in _packs(run):
        m = json.loads((pack / "manifest.json").read_text())
        assert [
            ln
            for ln in (pack / f"{name}.dyr").read_text().splitlines()
            if "'REPCA1'" in ln
        ] == REPCA1
        assert sorted(p.name for p in pack.glob("run_*.py")) == SCRIPTS
        assert "model_set" not in m


def test_a_campus_edited_after_its_freeze_is_not_cited(hub):
    _sidecar(hub)
    _island_campus(hub)
    spec = _declare(hub)
    _frozen(hub)
    spec["campus"]["name"] = "EDITED"
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    status = _status(_run(hub))
    assert (status["model_set"], status["model_set_note"]) == (None, ce.PSSE_NOT_CITED)
    listing = ce.psse_bundles(hub)
    assert (listing["plant"], listing["model_set"], listing["model_set_note"]) == (
        "PV",
        None,
        ce.PSSE_NOT_CITED,
    )


def test_a_stored_model_set_whose_freeze_went_stale_is_not_cited(hub):
    """GK A2 G6: the campus still matches the stored model set (a YAML comment
    changes its bytes, not its description), but the tracker freeze naming it
    no longer does."""
    _sidecar(hub)
    _island_campus(hub)
    _declare(hub)
    ms = _frozen(hub)
    with _campus_file(hub).open("a") as f:
        f.write("# reviewed\n")
    spec = yaml.safe_load(_campus_file(hub).read_text())
    assert (
        store.matching(tracker.model_sets_dir(hub), spec, {ms.model_set_id})[
            0
        ].model_set_id
        == ms.model_set_id
    )
    assert tracker.citable_model_sets(hub) == frozenset()
    assert _status(_run(hub))["model_set"] is None


def test_a_campus_without_the_key_is_passed_as_before_whatever_the_store_holds(hub):
    from gridspine.drivers import campus_study as cs

    _sidecar(hub)
    _island_campus(hub)
    campus = ce.campus_dir(hub) / ce.CAMPUS_FILE
    spec = yaml.safe_load(campus.read_text())
    for unit in spec["campus"]["units"].values():
        if (
            unit["kind"] == "load"
        ):  # the hashes are of 0.98, the default then (LOAD-PF-1)
            unit["pf"] = {"value": 0.98, "source": "assumed"}
    campus.write_text(yaml.safe_dump(spec, sort_keys=False))
    _frozen(hub)  # a fresh freeze of this very campus is in the store
    run = _run(hub)
    status = json.loads((run / ce.PSSE_STATUS_FILE).read_text())
    # DC review 08 adds only what the bundles carry of the filter design (here none) and the record read.
    assert status.pop(ce.FILTER_STATUS_KEY) == {
        "branches": [],
        "record_sha256": ce.harmonic_filter_record_sha256(run),
    }
    assert json.dumps(status) == MASTER_STATUS
    assert {
        k: hashlib.sha256(v).hexdigest() for k, v in _tree(run / "psse").items()
    } == MASTER_SHA256
    mine = _tree(run / "psse")
    cs.psse_campus(run, cs.island_hours(run))  # today's call, on the same run
    assert _tree(run / "psse") == mine
    for name, pack in _packs(run):
        assert "model_set" not in json.loads((pack / "manifest.json").read_text())
        assert not list(pack.glob("run_*.py"))


def test_a_plant_the_campus_refuses_fails_the_save_and_the_whole_study(hub):
    """GK A2 G9: a bad ``pcc.plant`` is refused when the campus is saved, and a
    file that carries one anyway refuses the whole study at prepare, not only
    its PSS/E step."""
    from fastapi import HTTPException

    _sidecar(hub)
    _island_campus(hub)
    with pytest.raises(HTTPException) as err:
        _declare(hub, {"unit": "BESS", "transformer": "GRID_IMPORT"})
    assert "campus.pcc.plant.unit: 'BESS' is not a grid-following converter" in str(
        err.value.detail
    )
    spec = yaml.safe_load(_campus_file(hub).read_text())
    spec["campus"]["pcc"]["plant"] = {"unit": "BESS", "transformer": "GRID_IMPORT"}
    _campus_file(hub).write_text(yaml.safe_dump(spec, sort_keys=False))
    with pytest.raises(
        Exception,
        match=r"campus\.pcc\.plant\.unit: 'BESS' is not a grid-following converter",
    ):
        _run(hub)
    assert not (ce.campus_dir(hub) / "run").exists()


def test_an_unreadable_tracker_cites_nothing_says_so_and_the_study_goes_on(hub):
    _sidecar(hub)
    _island_campus(hub)
    _declare(hub)
    _frozen(hub)
    tracker.tracker_path(hub).write_text("{not json")
    status = _status(_run(hub))
    assert (status["plant"], status["model_set"], status["model_set_note"]) == (
        "PV",
        None,
        ce.PSSE_TRACKER_UNREADABLE,
    )
    assert status["bundles"]


def test_a_pack_error_keeps_the_plant_and_its_citation_beside_it(hub, monkeypatch):
    """GK A2 G10: the error and the citation are both recorded, neither hides the other."""
    from gridspine.schema.contracts import ContractError

    _sidecar(hub)
    _island_campus(hub)
    _declare(hub)
    ms = _frozen(hub)

    def refuse(*a, **k):
        raise ContractError("psse pack: refused for the test")

    monkeypatch.setattr(ce.cs, "psse_campus", refuse)
    run = _run(hub)
    assert _status(run) == {
        "error": "psse pack: refused for the test",
        "plant": "PV",
        "model_set": ms.model_set_id,
    }
    listing = ce.psse_bundles(hub)
    assert (listing["error"], listing["plant"], listing["model_set"]) == (
        "psse pack: refused for the test",
        "PV",
        ms.model_set_id,
    )

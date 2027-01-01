#!/usr/bin/env bash
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# The list and hash tests that stop a batch most often. Run it in the checkout of the change, before HANDOFF.
# Usage: bash listtests.sh [python]   (from anywhere inside the checkout)
set -u
cd "$(git rev-parse --show-toplevel)/pypsa-gui/backend" || exit 2
all="test_tool_error_kind_manifest test_library_defaults_pack_dc_it_hardware test_route_chat_disposition
test_not_via_chat test_route_length test_golden_coverage test_chat_tools_endpoint_map test_registry_fragments
test_integrated_design_inputs test_hourly_assumption_audit test_energization_extendable test_catalogue_settings
test_tool_fragments test_packaging_requirements test_template_names_in_engines"
run=()
for t in $all; do
  if [ -f "tests/$t.py" ]; then run+=("tests/$t.py"); else echo "not in this checkout: $t"; fi
done
run+=("tests/test_profile_endpoint.py::test_one_place_builds_sdk_clients")
# One process for each file, four at a time: a full run is as long as its slowest file.
log=$(mktemp -d)
printf '%s\n' "${run[@]}" | xargs -P "${JOBS:-4}" -I{} sh -c '
  n=$(basename "$3" | cut -d: -f1); s=$(date +%s)
  "$1" -m pytest -q -p no:cacheprovider "$3" > "$2/$n.log" 2>&1; c=$?
  echo "$([ $c = 0 ] && echo ok || echo RED) $(($(date +%s) - s))s $n"
  [ $c = 0 ] || { touch "$2/red"; grep -E "^(FAILED|ERROR)" "$2/$n.log"; }' sh "${1:-python}" "$log" {}
if [ -e "$log/red" ]; then echo "RED, logs in $log"; exit 1; fi
echo "all green"

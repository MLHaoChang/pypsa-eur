# shards.sh <worktree> <core|undo|all>: the files in four parallel processes, longest first; prints failures and sums
S=/tmp/claude-0/s/269909315304/scratchpad; export SECRET_KEY=x$(openssl rand -hex 32) PATH=/root/.venv-pypsa-gui/bin:$PATH
w=$1; export PYTHONPATH=$S/$w/pypsa-gui/backend:$S/$w; cd $S/$w/pypsa-gui/backend
A="$(ls tests/test_integrated_design_*.py tests/test_report_integrated_design.py tests/test_not_via_chat.py tests/test_template_names_in_engines.py tests/test_capex_budget_single_period.py tests/test_report_revisions.py tests/test_harness_revision_drafts.py tests/test_harness_run_monitor.py tests/test_site_facts.py tests/test_result_views.py tests/test_assurance_contracts.py tests/test_guides.py 2>/dev/null)"
B="$(grep -cE 'undo' $(grep -lE 'network_undo|undo_service|network/undo' tests/*.py) | awk -F: '$2>=6 && $1 !~ /conftest|viewer_role|routes_with_a_project|market_packs|document_values/ {print $1}')"
case $2 in core) L="$A";; undo) L="$B tests/test_integrated_design_take.py";; *) L="$A $B";; esac
D=$S/sh-$w-$2; rm -rf $D; mkdir $D; echo "== $w $2 $(git rev-parse HEAD)"
printf '%s\n' $L | sort -u | xargs ls -S | xargs -P 4 -I{} sh -c 'python -m pytest -v --tb=short -p no:cacheprovider {} > '$D'/$(basename {}).log 2>&1; echo "$? {}" >> '$D/exits
grep -v "^0 " $D/exits; grep -hE "^(FAILED|ERROR)" $D/*.log | cut -c1-220; echo "files $(wc -l < $D/exits), passed $(grep -hoE '[0-9]+ passed' $D/*.log | awk '{s+=$1} END{print s}')"

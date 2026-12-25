# checks of the three stacked branches, one after the other
S=/tmp/claude-0/s/269909315304/scratchpad; export SECRET_KEY=x$(openssl rand -hex 32) PATH=/root/.venv-pypsa-gui/bin:$PATH
for w in list chat show; do
  export PYTHONPATH=$S/$w/pypsa-gui/backend:$S/$w; cd $S/$w/pypsa-gui/backend/tests
  X="$(ls test_integrated_design_*.py test_report_integrated_design.py test_not_via_chat.py test_template_names_in_engines.py test_capex_budget_single_period.py test_report_revisions.py test_harness_revision_drafts.py test_harness_run_monitor.py test_site_facts.py test_result_views.py test_assurance_contracts.py test_guides.py $(grep -lE 'network_undo|network/undo' *.py) | sort -u | sed 's#^#tests/#')"
  echo "== $w $(git rev-parse HEAD)"; bash $S/check.sh $S/$w x nopush $X; tail -1 $S/check-$w.log
  if [ $w = show ]; then cd $S/$w/pypsa-gui/frontend; npx tsc --noEmit -p . ; npx vitest run > $S/front-$w.log 2>&1; grep -E "^ FAIL|Tests " $S/front-$w.log | sort -u; fi
done

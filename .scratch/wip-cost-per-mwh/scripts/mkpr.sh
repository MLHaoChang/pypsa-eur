# mkpr.sh worktree branch title body
S=/tmp/claude-0/s/349824521385/scratchpad; cd $S/$1; git push -u origin HEAD:$2 2>&1 | tail -1
/root/.venv-pypsa-gui/bin/python - "$2" "$3" "$4" > $S/p.json <<'P'
import json,sys
print(json.dumps({"title":sys.argv[2],"head":sys.argv[1],"base":"master","body":open(sys.argv[3]).read()}))
P
gh api -X POST repos/mlhaochang/pypsa-eur/pulls --input $S/p.json --jq '"\(.number) \(.head.sha) \(.html_url)"'

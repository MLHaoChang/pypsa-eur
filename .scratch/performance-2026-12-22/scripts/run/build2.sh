export npm_config_update_notifier=false
t(){ l="$1"; shift; s=$(date +%s.%N); "$@"; rc=$?; e=$(date +%s.%N); echo "TIME $l rc=$rc $(echo "$e-$s"|bc)"; }
t tsc_force npx tsc -b --force
t full npm run build
t ci npm ci --no-audit --no-fund
uptime

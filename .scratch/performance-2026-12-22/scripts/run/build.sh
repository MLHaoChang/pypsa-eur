# usage: flock bench.lock bash build.sh   (cwd = copy of frontend)
export npm_config_update_notifier=false
t(){ l="$1"; shift; s=$(date +%s.%N); "$@"; rc=$?; e=$(date +%s.%N); echo "TIME $l rc=$rc $(echo "$e-$s"|bc)"; }
t tsc npx tsc -b --force
t vite1 npx vite build
t vite2 npx vite build
t full npm run build
t sm npx vite build --sourcemap --outDir dist-map
uptime

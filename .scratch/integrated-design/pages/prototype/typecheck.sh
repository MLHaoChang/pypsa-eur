#!/usr/bin/env bash
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# Type check of the prototype with the app's own settings. Prints only errors in this folder.
here=$(cd "$(dirname "$0")" && pwd); fe=$(cd "$here/../../../../pypsa-gui/frontend" && pwd); t="$fe/tsconfig.proto.tmp.json"; trap 'rm -f "$t"' EXIT; n="$fe/node_modules"
cat > "$t" <<J
{"extends":"./tsconfig.json","compilerOptions":{"noEmit":true,"composite":false,"incremental":false,"lib":["ES2022","DOM","DOM.Iterable"],"paths":{"@app/*":["$fe/src/*"],"react":["$n/@types/react"],"react/*":["$n/@types/react/*"],"react-dom/*":["$n/@types/react-dom/*"],"recharts":["$n/recharts"],"lucide-react":["$n/lucide-react"]}},"include":["$here/*.tsx","$here/*.ts","src/vite-env.d.ts"]}
J
cd "$fe" && npx tsc -p "$t"

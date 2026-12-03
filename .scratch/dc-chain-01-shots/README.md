Shots for DC chain 01 (study-chain readiness rows). `node fake.mjs &` (fake /api/health on :8000), Vite on :5173, then `OUT=<dir> node shoot.mjs <guided|expert> <light|dark>`; downscale with `scripts/coord/shots.sh`. `/api/projects/Demo/flow` is a Playwright mock whose `readiness` section holds three `study_chain` items.
Guided shows the rows, cropped to the Readiness list and its note (no other surface), with no Open links on study-chain rows.

Expert: its Issues panel skips sections without a state of their own (readiness), so it does not list these rows today; no Expert shot is committed.

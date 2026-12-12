#!/bin/bash
# Reproducible FULL browser run on an ISOLATED, SEEDED throwaway server (never the user's live UI on 8200, never the real data or FINAL_OUTPUTs).
#   usage (from FINAL_UI/tests/e2e):  ./run_all.sh [port] [shard]        e.g.  ./run_all.sh 8261 1/3
#   SPECS="35-v8-comparison-cost 36-weldments-ui" ./run_all.sh 8261       runs only those spec files (no .spec.ts suffix)
#   TESTS="tests/17-keyboard.spec.ts:6" ./run_all.sh 8261                    runs only those tests (file:line)
# Needs FINAL_UI/.venv and node_modules. Seeds what the older specs assume: gradeable parts with output, a part that belongs to a real
# session (layout audit) and the v7/v8 reverse fixtures. Writes the full list reporter output to $S/e2e.txt and prints the summary.
PORT="${1:-8261}"
SHARD="${2:-}"
UI="$(cd ../.. && pwd)"
REPO="$(cd ../../../2D-3D-CAD-Test-Generation && pwd)"
if netstat -ano | grep -qE "127.0.0.1:$PORT .*LISTENING"; then echo "port $PORT is already in use (a stale server?): refusing to test it"; exit 2; fi
S="$(mktemp -d)"
export MCAGENT_REPO="$REPO" MCAGENT_DATA="$S/data" MCAGENT_FINAL_OUTPUTS="$S/final" PYTHONUTF8=1
export MCAGENT_ASSEMBLY=1     # the Assembly / Weldments specs (36, 37, 42) need the Assembly API on; it is OFF by default in the app
# Hermetic by default: the specs assume the bundled demo catalog, so point the MTI library at a file that does not exist (an explicit path is
# authoritative, no fallback to config/mti). E2E_WITH_MTI=1 keeps the machine's installed company library (specs 30/38/39 accept both).
[ -z "$E2E_WITH_MTI" ] && export MTI_MATERIALS_PATH="$S/no-company-library.sldmat"
mkdir -p "$S/data" "$S/final"
PY="$UI/.venv/Scripts/python.exe"; [ -f "$PY" ] || PY=python
"$PY" helpers/make_v8_fixture.py "$S/data" reset >/dev/null 2>&1
"$PY" helpers/make_v7_fixture.py "$S/data" reset >/dev/null 2>&1
for n in V5SeedA V6SeedA V8SeedA; do "$PY" helpers/make_scored_part.py "$S/final" $n good >/dev/null 2>&1; done
for n in V5SeedB V6SeedB V8SeedB; do "$PY" helpers/make_scored_part.py "$S/final" $n badhole >/dev/null 2>&1; done
( cd "$UI" && "$PY" -m uvicorn app:app --app-dir server --host 127.0.0.1 --port "$PORT" > "$S/server.log" 2>&1 & echo $! > "$S/pid" )
for i in $(seq 1 60); do curl -s -o /dev/null "http://127.0.0.1:$PORT/api/status" && break; sleep 1; done
export BASE_URL="http://127.0.0.1:$PORT" STAGE2_OUT="$S/final" E2E_REPO="$REPO"
"$PY" helpers/seed_session_part.py "$BASE_URL" "$S/final" V8Audit >/dev/null 2>&1
ARGS=(--reporter=list)
[ -n "$SHARD" ] && ARGS+=("--shard=$SHARD")
FILES=()
if [ -n "$SPECS" ]; then for s in $SPECS; do FILES+=("tests/$s.spec.ts"); done; fi
# TESTS="tests/35-v8-comparison-cost.spec.ts:59 tests/17-keyboard.spec.ts:6" runs exactly those tests (file:line)
if [ -n "$TESTS" ]; then for t in $TESTS; do FILES+=("$t"); done; fi
npx playwright test "${FILES[@]}" "${ARGS[@]}" > "$S/e2e.txt" 2>&1
tail -25 "$S/e2e.txt" | grep -E "passed|failed|skipped|flaky|did not run|^\s+[0-9]+ "
grep -E "^\s+x " "$S/e2e.txt" | cut -c1-200
# stop the server by PORT: $! is an MSYS pid, so killing it by pid leaves the Windows python server running
for pid in $(netstat -ano | grep -E "127.0.0.1:$PORT .*LISTENING" | awk '{print $5}' | sort -u); do taskkill //PID "$pid" //F >/dev/null 2>&1; done
echo "scratch: $S"

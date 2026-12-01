#!/bin/sh
# Layer 2 + 3: two full runs from an empty database, then diff the normalised reports.
set -e
PY=.venv/Scripts/python
run() {
  tag=$1
  rm -rf data/pramaan.db data/pramaan.db-wal data/pramaan.db-shm data/uploads/NH753B
  echo "== run $tag: database deleted: $(ls data/pramaan.db 2>/dev/null || echo 'yes, no data/pramaan.db')"
  start=$(date +%s)
  $PY -m app.cli init-db
  $PY -m app.cli ingest samples/ --case NH753B > out/ingest_$tag.log 2>&1
  grep -E "^case|^  [^ ]|skipped|Error|Traceback" out/ingest_$tag.log || true
  $PY -m app.cli validate --case NH753B > out/validate_$tag.log
  head -1 out/validate_$tag.log
  $PY -m app.cli report --case NH753B --out out/run_$tag.json
  $PY -m app.cli gate --case NH753B --expected docs/EXPECTED.yaml --out out/gate_$tag.json > out/gate_$tag.txt
  echo "== run $tag took $(( $(date +%s) - start )) s"
}
run a
run b
if cmp -s out/run_a.json out/run_b.json; then echo "DETERMINISTIC: out/run_a.json == out/run_b.json"; else echo "DIFFERENT"; diff out/run_a.json out/run_b.json | head -40; fi
if cmp -s out/gate_a.txt out/gate_b.txt; then echo "gate output identical"; else echo "gate output DIFFERS"; fi

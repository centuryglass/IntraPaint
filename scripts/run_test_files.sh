#!/usr/bin/env bash
# Runs test files in parallel, each in its own pytest process, for CI's reporting-only macOS job.
#
# Usage: scripts/run_test_files.sh OUTPUT_DIR < list of test files
#
# A test that fails while building the main window leaves widgets behind that slow every later test in its process, so
# a run with many such failures needs a process per file to finish. Writes each file's pytest output to OUTPUT_DIR,
# under the file's path with "/" as "-", and the files that failed to OUTPUT_DIR/failed.txt. Exits 1 if any did.
# JOBS sets how many run at once (default 3). Works with macOS's bash 3.2.
set -u

run_file() {
    local start=$SECONDS status=0 log
    log="$OUT/$(echo "${1%.py}" | tr / -).log"
    python -m pytest -p no:cacheprovider "$1" > "$log" 2>&1 || status=$?
    # pytest exits 5 when a file's tests are all deselected.
    if [ $status -eq 0 ] || [ $status -eq 5 ]; then
        echo "ok $1 ($((SECONDS - start))s)"
    else
        echo "$1" >> "$OUT/failed.txt"
        echo "FAILED $1 (exit $status, $((SECONDS - start))s): $(tail -n 1 "$log")"
    fi
}

export OUT="$1"
export -f run_file
mkdir -p "$OUT"
: > "$OUT/failed.txt"
xargs -P "${JOBS:-3}" -I{} bash -c 'run_file "$1"' _ {}
echo "$(wc -l < "$OUT/failed.txt") test files failed."
[ ! -s "$OUT/failed.txt" ]

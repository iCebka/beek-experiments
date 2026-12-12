#!/usr/bin/env bash
set -Eeuo pipefail

# ------------------------------------------------------------
# Fixed parameters
# ------------------------------------------------------------
KIVI_ROOT="/home/satt/icebka/usfq/thesis/code/final-lap/Kivi"
CASE="c3"
DEST_DIR="/home/satt/icebka/usfq/thesis/code/final-lap/results/c3-b5/h1z1"

BIN_DIR="${KIVI_ROOT}/bin"
LOG="${BIN_DIR}/raw-trail.txt"

# ------------------------------------------------------------
# Preflight checks
# ------------------------------------------------------------
if [[ ! -f "${BIN_DIR}/kivi_runner.py" ]]; then
    echo "ERROR: kivi_runner.py not found in ${BIN_DIR}" >&2
    exit 1
fi

mkdir -p -- "$DEST_DIR"

# Avoid mixing experiments or overwriting a prior snapshot.
if [[ -n "$(find "$DEST_DIR" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
    echo "ERROR: Destination is not empty: $DEST_DIR" >&2
    echo "Choose an empty destination for this experiment." >&2
    exit 1
fi

printf 'Kivi source: %s\n' "$KIVI_ROOT"
printf 'Configuration: %s\n' "$CASE"
printf 'Destination: %s\n' "$DEST_DIR"

# Remove only the prior text trace; other Kivi artifacts are not cleaned.
rm -f -- "$LOG"

# ------------------------------------------------------------
# Run Kivi from Kivi/bin, keeping the Python process exit code.
# Continue to collect evidence even if the runner exits nonzero.
# ------------------------------------------------------------
set +e
(
    cd -- "$BIN_DIR" || exit 1
    export LOG
    python3 kivi_runner.py -o -c "$CASE" -lf "$LOG"
) 2>&1 | tee "${DEST_DIR}/kivi-run.log"
run_status=${PIPESTATUS[0]}
set -e

# ------------------------------------------------------------
# Copy complete output directories, preserving permissions,
# timestamps and symlinks. Keep originals in the Kivi checkout.
# ------------------------------------------------------------
for directory in bin results temp; do
    source_path="${KIVI_ROOT}/${directory}"
    if [[ -d "$source_path" ]]; then
        echo "Copying: ${source_path} -> ${DEST_DIR}/${directory}"
        cp -a -- "$source_path" "${DEST_DIR}/${directory}"
    else
        echo "WARNING: Missing directory: ${source_path}" >&2
    fi
done

# Clean artifacts

echo "Cleaning generated artifacts from the Kivi working tree..."

rm -f -- \
    "${BIN_DIR}/raw-trail.txt" \
    "${BIN_DIR}/pan" \
    "${BIN_DIR}/main.pml.trail" \
    "${BIN_DIR}/pan.t" \
    "${BIN_DIR}/pan.p" \
    "${BIN_DIR}/pan.m" \
    "${BIN_DIR}/pan.h" \
    "${BIN_DIR}/pan.c" \
    "${BIN_DIR}/pan.b"

TEMP_S3_3="${KIVI_ROOT}/temp/s3/3"
rm -rf -- "${TEMP_S3_3}/min_exp"
rm -f -- \
    "${TEMP_S3_3}/main.pml" \
    "${TEMP_S3_3}/intentsCheck.pml" \
    "${TEMP_S3_3}/event.pml" \
    "${TEMP_S3_3}/config.pml"

echo "Cleanup finished (missing targets were ignored)."

printf '\nRunner exit status: %s\n' "$run_status" | tee -a "${DEST_DIR}/kivi-run.log"
printf 'Artifacts saved in: %s\n' "$DEST_DIR"

exit "$run_status"

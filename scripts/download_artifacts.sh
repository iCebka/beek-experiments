#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CACHE="$ROOT/.release-assets"
MANIFEST="$ROOT/artifacts-manifest.tsv"
CHECKSUMS="$ROOT/SHA256SUMS"
BASE_URL="$(cat "$ROOT/artifacts-base-url.txt")"
GROUP="${1:-all}"

mkdir -p "$CACHE"

download_and_verify() {
    local asset="$1"
    local archive="$CACHE/$asset"
    local checksum

    checksum="$(awk -v name="$asset" '$2 == name' "$CHECKSUMS")"

    if [[ -z "$checksum" ]]; then
        echo "Missing checksum for $asset" >&2
        return 1
    fi

    if [[ ! -f "$archive" ]]; then
        curl --fail --location --retry 3 \
            "$BASE_URL/$asset" \
            --output "$archive.part"

        mv "$archive.part" "$archive"
    fi

    (
        cd "$CACHE"
        printf '%s\n' "$checksum" | sha256sum -c -
    )
}

found=0

while IFS=$'\t' read -r group asset destination members; do

    [[ -n "$group" ]] || continue
    [[ "$GROUP" == "all" || "$GROUP" == "$group" ]] || continue

    found=1
    target="$ROOT/$destination"

    # Backward compatibility with the formal experiment entries.
    members="${members:-results}"
    IFS=',' read -ra entries <<< "$members"

    echo "Processing $asset"

    installed=0

    for entry in "${entries[@]}"; do
        if [[ -e "$target/$entry" || -L "$target/$entry" ]]; then
            installed=$((installed + 1))
        fi
    done

    if (( installed == ${#entries[@]} )); then
        echo "Existing destination, skipped; not verifying or overwriting."
        continue
    elif (( installed > 0 )); then
        echo "Partial destination exists: $destination" >&2
        echo "Move existing output directories before restoring." >&2
        exit 1
    fi

    # Resolve either a single archive or its numbered parts.
    if awk -v name="$asset" \
        '$2 == name {found=1} END {exit !found}' \
        "$CHECKSUMS"; then

        parts=("$asset")
    else
        mapfile -t parts < <(
            awk -v prefix="$asset.part-" \
                'index($2, prefix) == 1 {print $2}' \
                "$CHECKSUMS" | LC_ALL=C sort
        )
    fi

    if (( ${#parts[@]} == 0 )); then
        echo "No files found for $asset" >&2
        exit 1
    fi

    archives=()

    for part in "${parts[@]}"; do
        download_and_verify "$part"
        archives+=("$CACHE/$part")
    done

    mkdir -p "$target"

    (
        stage="$(mktemp -d "$target/.artifact.XXXXXX")"
        trap 'rm -rf -- "$stage"' EXIT

        # Concatenate parts directly into tar, without a second archive.
        cat "${archives[@]}" | tar -xzf - -C "$stage"

        # Validate archive layout before installing.
        expected="$(printf '%s\n' "${entries[@]}" | LC_ALL=C sort)"
        actual="$(find "$stage" -mindepth 1 -maxdepth 1 \
            -printf '%f\n' | LC_ALL=C sort)"

        if [[ "$expected" != "$actual" ]]; then
            echo "Unexpected archive layout: $asset" >&2
            exit 1
        fi

        for entry in "${entries[@]}"; do
            test -d "$stage/$entry"

            if [[ -e "$target/$entry" || -L "$target/$entry" ]]; then
                echo "Destination already exists: $entry" >&2
                exit 1
            fi
        done

        for entry in "${entries[@]}"; do
            mv -T "$stage/$entry" "$target/$entry"
            echo "Installed: $destination/$entry"
        done
    )

done < "$MANIFEST"

if [[ "$found" -eq 0 ]]; then
    echo "Unknown artifact group: $GROUP" >&2
    exit 1
fi

echo "Done."

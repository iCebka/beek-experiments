#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CACHE="$ROOT/.release-assets"
MANIFEST="$ROOT/artifacts-manifest.tsv"
CHECKSUMS="$ROOT/SHA256SUMS"
BASE_URL="$(cat "$ROOT/artifacts-base-url.txt")"
GROUP="${1:-all}"

mkdir -p "$CACHE"

found=0

while IFS=$'\t' read -r group asset destination; do
    [[ -n "$group" ]] || continue
    [[ "$GROUP" == "all" || "$GROUP" == "$group" ]] || continue

    found=1
    archive="$CACHE/$asset"
    target="$ROOT/$destination"

    echo "Processing $asset"

    if [[ -e "$target/results" ]]; then
        echo "Results already exist; not overwriting."
        continue
    fi

    if [[ ! -f "$archive" ]]; then
        curl --fail --location --retry 3 \
            "$BASE_URL/$asset" \
            --output "$archive.part"

        mv "$archive.part" "$archive"
    fi

    checksum="$(awk -v name="$asset" '$2 == name' "$CHECKSUMS")"

    if [[ -z "$checksum" ]]; then
        echo "Missing checksum for $asset" >&2
        exit 1
    fi

    (
        cd "$CACHE"
        printf '%s\n' "$checksum" | sha256sum -c -
    )

    mkdir -p "$target"

    (
        stage="$(mktemp -d "$target/.artifact.XXXXXX")"
        trap 'rm -rf -- "$stage"' EXIT

        tar -xzf "$archive" -C "$stage"

        test -d "$stage/results"
        mv -T "$stage/results" "$target/results"
    )

    echo "Installed: $destination/results"

done < "$MANIFEST"

if [[ "$found" -eq 0 ]]; then
    echo "Unknown artifact group: $GROUP" >&2
    exit 1
fi

echo "Done."

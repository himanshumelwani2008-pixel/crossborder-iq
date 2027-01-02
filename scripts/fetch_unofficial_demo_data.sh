#!/usr/bin/env bash
# Copies the synthetic demo data the local full-stack demo needs from the
# UNOFFICIAL upload branch into local-data/ (ignored by git).
#
# NOT the official Data package: the official archive
# (CrossBorderIQ_Updated_2026-12-29_Updated.zip) has not been made available.
# The copy is pinned to one commit and checked; only data folders are taken
# (07 demo history, 10 Priority 3 CSVs, 12 FX snapshot); no code from it runs.
set -euo pipefail

PINNED=8e11df9eee885174e1a1b923484ed85db920d657
BRANCH=upload/crossborder-iq-2026-12-29
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/local-data/unofficial-8e11df9"
FOLDERS=(07_synthetic_demo_data 10_priority3_synthetic_data 12_live_data)

cd "$ROOT"
if ! git cat-file -e "$PINNED^{commit}" 2>/dev/null; then
  git fetch --no-tags origin "refs/heads/$BRANCH"
fi
git cat-file -e "$PINNED^{commit}" || { echo "Pinned commit $PINNED not available" >&2; exit 1; }

rm -rf "$DEST"
mkdir -p "$DEST"
paths=()
for folder in "${FOLDERS[@]}"; do paths+=("crossborder-iq-data/$folder"); done
git archive --format=tar "$PINNED" "${paths[@]}" | tar -x -C "$DEST" --strip-components=1
# Provider pricing has one source: the repository's own providers.json.
rm -f "$DEST/07_synthetic_demo_data/providers.json"
cat > "$DEST/NOT_OFFICIAL.txt" <<NOTE
Synthetic demo data copied from branch $BRANCH at commit $PINNED.
This is NOT the official Data package. Do not describe it as official.
NOTE
for folder in "${FOLDERS[@]}"; do test -d "$DEST/$folder" || { echo "missing $folder" >&2; exit 1; }; done
echo "Unofficial synthetic demo data in $DEST"

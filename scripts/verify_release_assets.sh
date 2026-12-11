#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ASSET_DIR="${KURINA_RELEASE_ASSETS:-$(cd "$ROOT/.." && pwd)/release-assets/releases}"
cd "$ROOT"
for tag in $(git tag --sort=version:refname); do
  v="${tag#v}"
  f="$ASSET_DIR/Kurina-v${v}-Test.zip"
  [[ -f "$f" ]] || { echo "MISSING $tag: $f"; exit 1; }
  echo "OK $tag  $(shasum -a 256 "$f" | awk '{print $1}')"
done

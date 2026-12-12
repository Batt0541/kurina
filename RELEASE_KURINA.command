#!/bin/bash
set -eu
cd "$(dirname "$0")"
read -r -p "New Kurina tag (e.g. v0.8.3): " tag
echo "Commit: $(git log -1 --oneline)"
read -r -p "Type RELEASE to validate and push $tag to origin: " answer
[[ $answer == RELEASE ]] || exit 1
exec bash scripts/release.sh "$tag"

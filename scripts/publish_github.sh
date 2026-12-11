#!/usr/bin/env bash
set -euo pipefail

# Publish the already-tagged Kurina archive to GitHub using GitHub CLI.
# Defaults to PRIVATE for safety. Usage:
#   ./scripts/publish_github.sh [repo-name]
# Example:
#   ./scripts/publish_github.sh kurina

REPO_NAME="${1:-kurina}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ASSET_DIR="${KURINA_RELEASE_ASSETS:-$(cd "$ROOT/.." && pwd)/release-assets/releases}"

command -v gh >/dev/null 2>&1 || { echo "GitHub CLI (gh) is required. Install with: brew install gh" >&2; exit 1; }
gh auth status >/dev/null
cd "$ROOT"

if ! git remote get-url origin >/dev/null 2>&1; then
  echo "Creating private GitHub repository: $REPO_NAME"
  gh repo create "$REPO_NAME" --private --source=. --remote=origin --push
else
  git push -u origin main
fi

git push origin --tags

for tag in $(git tag --sort=version:refname); do
  version="${tag#v}"
  asset="$ASSET_DIR/Kurina-v${version}-Test.zip"
  [[ -f "$asset" ]] || { echo "Missing release asset: $asset" >&2; exit 1; }
  if gh release view "$tag" >/dev/null 2>&1; then
    echo "Release $tag already exists; ensuring asset is uploaded"
    gh release upload "$tag" "$asset" --clobber
    continue
  fi
  tmp="$(mktemp)"
  changelog="Changelogs/CHANGELOG v${version}.txt"
  if git cat-file -e "$tag:$changelog" 2>/dev/null; then
    git show "$tag:$changelog" > "$tmp"
  else
    printf 'Historical Kurina release snapshot %s.\n' "$tag" > "$tmp"
  fi
  gh release create "$tag" "$asset" --title "Kurina $tag" --notes-file "$tmp"
  rm -f "$tmp"
done

echo "Published $(git tag | wc -l | tr -d ' ') tagged Kurina releases."
echo "Repository: $(gh repo view --json url -q .url)"

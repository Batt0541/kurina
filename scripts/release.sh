#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

validate() {
    echo "Compiling Python"
    python3 -m compileall -q kurina tests media_automator.py

    echo "Checking shell syntax"
    for script in scripts/*.sh *.command; do
        bash -n "$script"
    done

    echo "Checking JSON profiles and architecture"
    python3 - <<'PY'
import ast
import json
from pathlib import Path

profiles = sorted(Path("profiles").rglob("*.json"))
if not profiles:
    raise SystemExit("No JSON profiles found")
for path in profiles:
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise SystemExit(f"{path}: {exc}")
    if not isinstance(profile, dict):
        raise SystemExit(f"{path}: expected a JSON object")

# Terminal interaction belongs in the UI. The test suite also checks
# dependencies on the compatibility runtime and the UI adapter.
for layer in ("domain", "application"):
    for path in (Path("kurina") / layer).rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in {"input", "print"}:
                    raise SystemExit(f"{path}:{node.lineno}: move {node.func.id}() to the UI")
PY

    python3 -m unittest discover -s tests -v
}

if [[ $# != 1 ]]; then
    echo "Usage: $0 --check | vVERSION" >&2
    exit 2
fi
if [[ $1 == --check ]]; then
    validate
    exit 0
fi

tag=$1
if [[ $tag != v?* || $tag == */* ]] || ! git check-ref-format "refs/tags/$tag"; then
    echo "Expected a version tag such as v0.8.3" >&2
    exit 2
fi
commit=$(git rev-parse HEAD)
status=$(git status --porcelain)
if [[ -n $status ]]; then
    echo "Commit or set aside local changes before releasing." >&2
    exit 1
fi
validate
git tag -a "$tag" "$commit" -m "Kurina $tag"
git push origin "refs/tags/$tag"

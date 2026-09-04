#!/bin/bash
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE" || exit 1
export PYTHONPATH="$HERE${PYTHONPATH:+:$PYTHONPATH}"
/usr/bin/env python3 -m kurina
STATUS=$?
echo ""
echo "Kurina finished (status $STATUS)."
read -n 1 -s -r -p "Press any key to close..."
echo ""
exit $STATUS

#!/bin/sh
set -eu
cd "$(git rev-parse --show-toplevel)"
existing=$(git config --get core.hooksPath || true)
if [ -n "$existing" ] && [ "$existing" != .githooks ]; then
    echo "A custom hooks directory is already configured. Integrate the privacy hooks there." >&2
    exit 1
fi
for hook in "$(git rev-parse --git-common-dir)"/hooks/*; do
    case "$hook" in *.sample) continue ;; esac
    if [ -f "$hook" ] && [ -x "$hook" ]; then
        echo "Existing Git hooks detected. Integrate the privacy checks with them first." >&2
        exit 1
    fi
done
python3 -B scripts/privacy.py --require-private --staged
git config --local core.hooksPath .githooks
echo "Enabled EasyDNS privacy hooks for this clone."

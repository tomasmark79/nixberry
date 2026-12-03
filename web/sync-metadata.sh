#!/usr/bin/env bash
# Refresh web/src/metadata.json from NixBerry's public configurations and VERSION.
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
python3 "$script_dir/sync-metadata.py"
printf 'Updated %s/src/metadata.json\n' "$script_dir"

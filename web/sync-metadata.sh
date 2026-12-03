#!/usr/bin/env bash
# Refresh web/src/metadata.json from the current NixBerry flake metadata.
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
repo_root=$(cd -- "$script_dir/.." && pwd -P)
nix eval --json "path:$repo_root#nixberryMetadata" > "$script_dir/src/metadata.json"
printf 'Updated %s/src/metadata.json\n' "$script_dir"

#!/usr/bin/env python3
"""Generate web/src/metadata.json from NixBerry's public configurations and VERSION."""

import json
from pathlib import Path
import re

PRIVATE_CONFIGURATIONS = frozenset({
    "broucek",
    "broucek-vm",
    "nixon-rpi",
})

NAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")


def extract_description(path: Path) -> str:
    """Read an optional leading `# ...` comment from a configuration module."""
    try:
        first_line = path.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError):
        return ""
    if first_line.startswith("#"):
        return first_line.lstrip("#").strip()
    return ""


def collect_public_configurations(configurations_dir: Path) -> tuple[list[str], dict[str, str]]:
    names: list[str] = []
    descriptions: dict[str, str] = {}
    for entry in sorted(configurations_dir.iterdir(), key=lambda p: p.name):
        if entry.is_symlink():
            continue
        if entry.is_file() and entry.suffix == ".nix":
            name = entry.stem
            module_file = entry
        elif entry.is_dir() and (entry / "default.nix").is_file():
            name = entry.name
            module_file = entry / "default.nix"
        else:
            continue
        if not NAME_RE.match(name) or name in PRIVATE_CONFIGURATIONS:
            continue
        names.append(name)
        desc = extract_description(module_file)
        if desc:
            descriptions[name] = desc
    return names, descriptions


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    configurations, descriptions = collect_public_configurations(repo_root / "configurations")
    metadata = {
        "version": version,
        "backends": ["rpi", "libvirt", "hyperv", "proxmox", "virtualbox", "vmware"],
        "vmBackends": ["libvirt", "hyperv", "proxmox", "virtualbox", "vmware"],
        "configurations": configurations,
        "configurationDescriptions": descriptions,
        "filesystems": ["ext4", "btrfs"],
        "deploymentMethods": ["image", "iso"],
        "securityModes": ["none", "luks"],
    }
    output = repo_root / "web" / "src" / "metadata.json"
    output.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

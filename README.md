# NixBerry

<p align="center">
  <img src="assets/NixBerryLogo.svg" alt="NixBerry logo" width="240">
</p>

<p align="center">
  <a href="https://github.com/tomasmark79/nixberry/actions/workflows/checks.yml"><img src="https://github.com/tomasmark79/nixberry/actions/workflows/checks.yml/badge.svg?branch=main" alt="GitHub Actions checks"></a>
  <a href="flake.nix"><img src="https://img.shields.io/badge/Nix-flakes-5277C3?logo=nixos&amp;logoColor=white" alt="Nix flakes"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-16A34A" alt="MIT license"></a>
</p>

Build, provision, update, back up and move declarative NixOS systems across
Raspberry Pi 5 and virtual machines running under QEMU/KVM (libvirt), Hyper-V,
Proxmox VE, VirtualBox or VMware Workstation. Each target has its own
declaration and selects the configuration that supplies its packages and
services—or you can consume NixBerry from your own repository via
`nixberry.lib.mkRecipe`.

- **One config, six targets**: manage Raspberry Pi 5 alongside five hypervisors with native disk formats (QCOW2, VHDX Generation 2, VDI, VMDK), matching guest agents and platform-agnostic network facts (`config.nixberry.network`).
- **Plan → Apply → Verify workflow**: preview package changes with `nixberry diff` (runs local `nvd` over SSH metadata without importing unsigned store paths), apply explicitly with `--apply` from an immutable recipe snapshot and verify live state with `verify` and `doctor`.
- **Zero agents on hosts**: managed targets and hypervisors need no NixBerry installation—only SSH, Python and native hypervisor tools.
- **Flexible and air-gapped provisioning**: prebuilt disk images (default) or clean ISO installs for VMs, recovery SD media for Raspberry Pi 5 and self-contained offline bundles (`nixberry export`) with `SHA256SUMS`, `manifest.json`, frozen `recipe/` and hypervisor handoff guides.
- **LUKS, Btrfs and independent recovery**: optional LUKS root encryption prepared outside `/nix/store` with pinned early-boot SSH unlock (`unlock`), Btrfs subvolumes (`@root`, `@snapshots`, `@swap`), local snapshots and encrypted `restic` backups that can verify and recover data and source recipes without the original machine.
- **On-demand local web UI**: run `nixberry ui` for fleet and topology views, `Ctrl+K` search, diffs, a VM declaration wizard, Plan → Apply gates and an integrated browser PTY terminal (`ssh`, `unlock`)—bound to `127.0.0.1` with a session token and no background daemon.
- **Try it in the browser**: build ready-to-use external `nixberry.lib.mkRecipe` flakes as a ZIP with [NixBerry Studio](https://tomasmark79.github.io/nixberry/), a zero-dependency static web generator.

## Built on

NixBerry composes standard Nix ecosystem tools rather than replacing them:

- **NixOS & Nix flakes** (`nixpkgs` + optional `nixos-unstable`) for declarative systems, `nixberry.lib.mkRecipe` composition and `nix copy` / `switch-to-configuration` updates
- **[nixos-raspberrypi](https://github.com/nvmd/nixos-raspberrypi)** for Raspberry Pi 5 support, boot images and recovery SD media
- **[disko](https://github.com/nix-community/disko)** and **[nixos-anywhere](https://github.com/nix-community/nixos-anywhere)** for declarative partitioning, LUKS/Btrfs layouts, VM disk images and remote installation
- **[nvd](https://khumba.net/projects/nvd)** for package diff previews (`diff`) and generation history (`diffg`)
- **restic** and **age** for encrypted backups and independent recovery

## First run

On an x86_64 Linux computer with Bash, Git, SSH and Nix with flakes enabled,
clone the recipe and list its targets. [Management computer setup](docs/cli.md#management-computer)

```sh
git clone https://github.com/tomasmark79/nixberry.git
cd nixberry
export PATH="$PWD:$PATH"
nixberry list
```

A fresh checkout has an empty inventory. To add your first target, follow
the [Raspberry Pi 5 guide](docs/rpi-recovery.md) or the [VM guide](docs/vm.md).
Run `nixberry ui` to open the [local web interface](docs/cli.md#web-ui).

## Updates

**One `flake.lock` supplies dependencies for every configuration using the same
NixBerry recipe.** Run `nix flake update --flake .` in the recipe checkout.
The next build of each target uses the updated inputs together with its own
configuration. This also applies to configurations
kept in a separate repository. The update changes only the recipe lockfile.

To deploy one target, replace `rpi-demo` with its name from `nixberry list`.

```sh
nixberry diff rpi-demo
nixberry update rpi-demo --apply
nixberry verify rpi-demo
```

Git ignores local machine declarations, `hosts.local.nix` and `admin.pub`.
Back them up separately.

## Guides

- [Raspberry Pi 5](docs/rpi-recovery.md) · [Virtual machines](docs/vm.md)
- [CLI and troubleshooting](docs/cli.md) · [Configuration and local files](docs/reference.md)
- [Backups and restore](docs/backups.md) · [Encryption and unlocking](docs/security.md)
- [VM networking](docs/vm-networking.md) · [Offline bundles](docs/offline.md)
- [Router setup](docs/router.md) · [Retro gaming](docs/retrogaming.md)

[MIT license](LICENSE) · [Matrix channel](https://matrix.to/#/#tomasmark79:matrix.org)

# NixBerry

<p align="center">
  <img src="assets/NixBerryLogo.svg" alt="NixBerry logo" width="240">
</p>

<p align="center">
  <a href="https://github.com/tomasmark79/nixberry/actions/workflows/checks.yml"><img src="https://github.com/tomasmark79/nixberry/actions/workflows/checks.yml/badge.svg?branch=main" alt="GitHub Actions checks"></a>
  <a href="flake.nix"><img src="https://img.shields.io/badge/Nix-flakes-5277C3?logo=nixos&amp;logoColor=white" alt="Nix flakes"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-16A34A" alt="MIT license"></a>
</p>

Manage NixOS on Raspberry Pi 5 and on virtual machines running under QEMU/KVM
(libvirt), Hyper-V, Proxmox VE, VirtualBox or VMware Workstation. Each target
has its own declaration and selects the configuration that supplies its packages
and services.

- **Plan → Apply workflow**: preview package changes (`diff`), review before applying (`--apply`) and verify deployed state (`verify`).
- **Flexible provisioning**: prebuilt disk images (default) or clean ISO installs for VMs, recovery SD media for Raspberry Pi 5 and offline bundles for isolated networks.
- **No agent on hosts**: hypervisors and managed targets need no NixBerry installation—only SSH and native hypervisor tools.
- **Encryption and backups**: optional LUKS root encryption with remote initrd SSH unlock, Btrfs snapshots and encrypted backups (`restic`, `age`).
- **On-demand local web UI**: run `nixberry ui` for fleet views, diffs and VM setup without a background daemon.
- **Browser recipe generator**: build external `nixberry.lib.mkRecipe` flakes online with [NixBerry Studio](https://tomasmark79.github.io/nixberry/).

## Built on

NixBerry builds on standard Nix ecosystem tools rather than replacing them:

- **NixOS & Nix flakes** (`nixpkgs` + optional `nixos-unstable`) for declarative systems and `nix copy` / `switch-to-configuration` updates
- **[nixos-raspberrypi](https://github.com/nvmd/nixos-raspberrypi)** for Raspberry Pi 5 support, boot images and recovery SD media
- **[disko](https://github.com/nix-community/disko)** for declarative partitioning, LUKS/Btrfs layouts and VM disk images
- **[nvd](https://khumba.net/projects/nvd)** for package diff previews (`diff`) and generation history (`diffg`)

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

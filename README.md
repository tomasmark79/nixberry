# NixBerry

<p align="center">
  <img src="assets/NixBerryLogo.svg" alt="NixBerry logo" width="240">
</p>

Manage NixOS on Raspberry Pi 5 and on virtual machines running under QEMU/KVM
(libvirt), Hyper-V, Proxmox VE, VirtualBox or VMware Workstation. Each target
has its own declaration and selects the configuration that supplies its packages
and services.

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
NixBerry recipe.** Run `nix flake update --flake .` in the recipe checkout, or
use `nixupdateberry` on Nixon. The next build of each target uses the updated
inputs together with its own configuration. This also applies to configurations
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

- [CLI and troubleshooting](docs/cli.md) · [Configuration and local files](docs/reference.md)
- [Backups and restore](docs/backups.md) · [Encryption and unlocking](docs/security.md)
- [VM networking](docs/vm-networking.md) · [Offline bundles](docs/offline.md)
- [Router setup](docs/router.md) · [Retro gaming](docs/retrogaming.md)

[MIT license](LICENSE) · [Matrix channel](https://matrix.to/#/#tomasmark79:matrix.org)

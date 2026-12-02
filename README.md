# NixBerry

<p align="center">
  <img src="assets/NixBerryLogo.svg" alt="NixBerry logo" width="240">
</p>

<p align="center">
  <a href="https://github.com/tomasmark79/nixberry/actions/workflows/checks.yml"><img src="https://github.com/tomasmark79/nixberry/actions/workflows/checks.yml/badge.svg?branch=main" alt="GitHub Actions checks"></a>
  <a href="flake.nix"><img src="https://img.shields.io/badge/Nix-flakes-5277C3?logo=nixos&amp;logoColor=white" alt="Nix flakes"></a>
  <a href="docs/rpi-recovery.md"><img src="https://img.shields.io/badge/Raspberry_Pi-5-A22846?logo=raspberrypi&amp;logoColor=white" alt="Raspberry Pi 5"></a>
  <a href="docs/vm.md"><img src="https://img.shields.io/badge/VM_backends-5-2563EB" alt="5 VM backends"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-16A34A" alt="MIT license"></a>
</p>

NixBerry builds and manages NixOS systems on **Raspberry Pi 5**, **QEMU/KVM
(libvirt), Hyper-V, Proxmox VE, VirtualBox and VMware Workstation**. A local
machine declaration selects its configuration, hardware, network and resources.
The same locked recipe supplies updates, installation media and an on-demand
local [web UI](#web-ui).

## First run

Use an **x86_64 Linux** management computer with Bash, Git and an SSH client.
Debian with Nix works independently of NixOS and Nixon. If you need Nix,
follow the [Linux installation instructions](https://nixos.org/download/),
open a new terminal and run `nix --version`.

Enable `nix-command` and `flakes` if your installation has not enabled them
already. Add this line to your user [Nix configuration](https://nix.dev/manual/nix/stable/command-ref/conf-file.html)
(usually `~/.config/nix/nix.conf`; create the directory and file if needed):

```ini
extra-experimental-features = nix-command flakes
```

Clone the recipe and list its targets. Nix may download dependencies on the first run.

```sh
git clone https://github.com/tomasmark79/nixberry.git
cd nixberry
./nixberry list
export PATH="$PWD:$PATH"
```

On a fresh clone, “No targets are declared” means the launcher is working.
The `export` makes the shorter `nixberry` command available in this shell.

- Open the [web UI](#web-ui) with `nixberry ui`.
- Try a VM declaration without a hypervisor or SSH key. Run
  `nixberry new-libvirt-vm vm-demo-offline --offline`, then
  `nixberry show vm-demo-offline` to see its resources and network.
  This creates a local declaration file. See [offline bundles](docs/offline.md)
  when you are ready to build an image.
- To deploy a [Raspberry Pi 5](#start-with-a-raspberry-pi-5) or a
  [virtual machine](#deployment), first copy your administrator's **public**
  SSH key into the checkout. For example, run
  `test -e admin.pub || cp ~/.ssh/id_ed25519.pub admin.pub`.
  Use the path to your own public key and keep its private counterpart outside
  the checkout. If `admin.pub` already exists, check that it contains the intended key.

<a id="web-ui"></a>

## Web UI

NixBerry includes a local, on-demand web interface alongside the CLI:

```sh
nixberry ui
```

It binds only to `127.0.0.1` on a free TCP port (or `--port PORT`) with a
per-session token in the URL (or a persistent `0600` token file via
`--token-file PATH` / `NIXBERRY_UI_TOKEN_FILE` for a fixed service URL), opens
in the browser unless `--no-open` is passed and exits cleanly without running a
background daemon.

<p align="center">
  <img src="assets/ScreenShot Tool -20261202083241.png" alt="" width="40%">
  <img src="assets/ScreenShot Tool -20261202083140.png" alt="" width="40%">
  <img src="assets/ScreenShot Tool -20261202082146.png" alt="" width="40%">
  <img src="assets/ScreenShot Tool -20261202083311.png" alt="" width="40%">
</p>

- **Fleet and topology views**: browse declared hypervisors, Raspberry Pi 5
  boards and offline/direct-SSH targets, inspect live status and network
  interfaces, or jump to targets and actions with `Ctrl+K`.
- **Read-only inspection**: run `status`, `show`, `probe`, `doctor`, `verify`,
  `cleanup`, `diff`, `diffg`, `backups`, `snapshots` and `backup-check` without
  modifying targets.
- **Plan → Apply workflows and VM wizard**: review plans before applying
  `update`, `reproduce`, `backup`, `snapshot`, `export` or `reset` (with
  explicit target confirmation for resets), and scaffold new VM declarations
  with `+ New VM`.
- **Integrated PTY terminal**: run interactive `ssh`, `unlock`, `prepare-image`,
  `reproduce` and `install` sessions directly in the browser, with `EN`/`CS`
  language switching.

## Management computer

Managing remote machines does not require a local hypervisor. Local VM
deployment additionally needs the selected hypervisor, existing resources and
permissions described in the [VM guide](docs/vm.md#hosts). ARM builds that are
not available from a binary cache need an ARM builder or emulation; direct RPi
SSD preparation on x86 requires local ARM binfmt emulation and disk access,
as described in the [RPi guide](docs/rpi-recovery.md).

## Start with a Raspberry Pi 5

1. Copy [examples/rpi.nix](examples/rpi.nix) to `machines/rpi/rpi-demo.nix`.
   Replace its board serial, adapter MAC, SSD identity, addresses and capacity
   with your own values. The filename determines the CLI target name.
2. Follow [RPi installation and recovery](docs/rpi-recovery.md): prepare an
   attached SSD directly on Linux, or boot recovery SD media on the RPi.
   Direct preparation requires ARM binfmt emulation and an unencrypted target;
   [LUKS installation](docs/security.md#raspberry-pi-5) uses recovery media.
3. Boot from the SSD and run `nixberry verify rpi-demo`.
   Building or writing media alone does not verify physical boot.

Disk installation requires an explicit `--apply` and verified disk identity;
`--erase-existing` additionally permits erasing its existing contents. Installation
recreates the system, while [application recovery](docs/backups.md) restores data
separately. Keep a usable recovery SD and an independent backup.

For a first two-port router with DHCP and AdGuard Home, use the
[router quick start](docs/router.md). For a gamepad console, see
[retro gaming](docs/retrogaming.md). These are optional named configurations.

<a id="management"></a>

## Everyday management

Replace `rpi-demo` with your own target. The same commands manage installed VMs:

```sh
nixberry list
nixberry show rpi-demo
nixberry status rpi-demo
nixberry ssh rpi-demo
nixberry doctor rpi-demo
nixberry verify rpi-demo
```

`show` reads the declaration; `status` reads live state. `doctor` diagnoses
operational problems, and `verify` also checks the system against the recipe.
Use a specific target for a quick check; unqualified `status` queries all hosts.

<a id="updates"></a>

### Update

Edit the selected configuration or declaration, then:

```sh
nixberry diff rpi-demo
nixberry update rpi-demo
nixberry update rpi-demo --apply
nixberry verify rpi-demo
nixberry diffg rpi-demo
```

`update` alone shows a plan without connecting or building. `--apply` builds,
transfers and activates the system; services may restart. It does not resize
partitions or reboot automatically. `diff` compares the recipe with the running
system and may build locally; `diffg` compares the two highest retained server
generations. See [update options](docs/cli.md#updates) and
[RPi network changes](docs/rpi-recovery.md#updating-network-declarations).
Update dependencies separately with `nix flake update --flake .`.

<a id="backups"></a>

### Back up and recover

The selected configuration declares application data, writers and encrypted
Restic storage. Complete the [backup setup](docs/backups.md#configuration-owned-restic-uploads)
once, then use:

```sh
nixberry backup rpi-demo
nixberry backup rpi-demo --apply --json
nixberry ssh rpi-demo -- nixberry-restic backups --json
nixberry backup-check rpi-demo --json
nixberry ssh rpi-demo -- nixberry-restic verify-backup --snapshot SNAPSHOT_ID --json
```

Use a completed backup's `snapshotId`. Freshness checks require a configured
`maxAgeSeconds`; full verification authenticates the payload but does not test
application restoration. Source timers can run without the management computer.

A local Btrfs snapshot is temporary state on the source disk. A completed Restic
backup is encrypted application data and its recovery recipe on separate storage.
Ext4 uses cold capture, keeping declared writers stopped during upload. Neither
an exported image nor a Git commit backs up live application data.

Keep storage credentials, repository pins and independent recovery access outside
the source. The [backup guide](docs/backups.md) covers scheduling, retention,
source loss and restoration into a distinct prepared replacement. The selected
configuration's own guide supplies its service-specific recovery procedure.

<a id="configuration"></a>

## Configuration and local files

| Change                                        | Location                                                       |
| --------------------------------------------- | -------------------------------------------------------------- |
| Which RPi/SSD or VM, its identity and network | `machines/rpi/NAME.nix` or `machines/vm/NAME.nix`              |
| Packages and services                         | The module selected by `configuration` under `configurations/` |
| Console tools shared by server and lab recipes | [modules/server-tools.nix](modules/server-tools.nix) |
| Shared system settings and base packages | [modules/common.nix](modules/common.nix) |
| Hypervisor connections                        | Local `hosts.local.nix`, loaded by [hosts.nix](hosts.nix)      |
| Administrator public key                      | Local `admin.pub`                                              |

Each target selects one configuration, defaulting to `default`. For an existing
machine, edit that field and use `diff` and `update`. The
[technical reference](docs/reference.md#named-configurations) explains custom and
linked configurations, shared modules and platform boundaries.

**Concrete declarations, `hosts.local.nix` and `admin.pub` are ignored by Git.**
Back them up separately and restore them after cloning. Launchers include them
without `git add`. NixBerry has its own `flake.lock` and works independently of
Nixon. Exported recipes can include local configuration: review them before sharing.

<a id="deployment"></a>

## Virtual machines

Prepare an existing hypervisor, network and storage using the
[host templates](examples/hosts.nix) and [VM guide](docs/vm.md). Then, for example:

```sh
nixberry new-libvirt-vm vm-demo-libvirt --host local-libvirt
nixberry show vm-demo-libvirt
nixberry plan vm-demo-libvirt
nixberry reproduce vm-demo-libvirt --apply
nixberry verify vm-demo-libvirt
```

Review the generated declaration before deployment. Each backend has its own
`new-*-vm` command. `image` is the default; `--method iso` selects installation
onto a verified blank disk. [VM deployment](docs/vm.md#deploy-a-new-vm) explains
both methods. Existing VMs are not taken over or reinstalled automatically.

For a hypervisor managed by someone else, create a declaration with `--offline`
and [export a disk or ISO bundle](docs/offline.md). Direct SSH manages its installed
system, without granting hypervisor control. RPi uses physical recovery, with no
VM method selection or reset operation.

<a id="troubleshooting"></a>

## Troubleshooting and command help

| Situation                         | Next step                                                                     |
| --------------------------------- | ----------------------------------------------------------------------------- |
| Server does not respond           | `doctor TARGET`; inspect the physical or hypervisor console.                  |
| Activation reported an error | Check the reported generation and service states. Run the suggested journal and verification commands. If the new generation is active, verify it before staging its Restic recovery recipe. |
| SSH host key changed              | Independently verify the fingerprint; old keys are not removed automatically. |
| Need to inspect disk use          | `cleanup TARGET` previews findings without deleting.                          |
| Need to remove a managed VM       | Follow [protected reset](docs/vm.md#reset).                                   |

Disconnect a stuck interactive SSH session with **Enter, `~`, `.`**.
Use `nixberry --help` and the [CLI reference](docs/cli.md) for commands and write
boundaries. English is the default; `NIXBERRY_LANG=cs` selects Czech without
changing commands, JSON keys or external-tool output.

Load Bash completion with `source ./completion.bash`. Launcher and completion use
exported `NIXBERRY_RECIPE`, otherwise their project directory. Invalid explicit
paths fail without switching recipes.

| Detailed guide                                                                   | Purpose                                                            |
| -------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| [RPi recovery](docs/rpi-recovery.md)                                             | Direct SSD preparation, SD installation and physical networking.   |
| [Backups](docs/backups.md)                                                       | Application coverage, storage, schedules and independent recovery. |
| [VMs](docs/vm.md) · [VM networking](docs/vm-networking.md)                       | Hosts, deployment, adapters, SSH and removal.                      |
| [Offline bundles](docs/offline.md) · [Encryption](docs/security.md)              | Handoff and manual LUKS unlock.                                    |
| [Technical reference](docs/reference.md)                                         | Configuration ownership, Nix outputs and system details.           |
| [Testing](docs/test-plan.md) · [Platform contract](docs/platform-consistency.md) | Checks, supported variants and evidence boundaries.                |
| [Messages](docs/messages.md)                                                     | Translation and output conventions for contributors.               |

Author: Tomáš Mark. Source: [MIT license](LICENSE).
Dependencies and external tools retain their own licenses.
[Matrix channel](https://matrix.to/#/#nixberry:matrix.org).

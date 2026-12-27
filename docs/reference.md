# Technical reference

[← Main guide](../README.md) · [CLI](cli.md) · [Testing](test-plan.md)

## Configuration boundaries

| Area | Source |
| --- | --- |
| Hosts and connections | Local `hosts.local.nix`, loaded through [hosts.nix](../hosts.nix) |
| Local VM declarations and loader | [machines/vm/](../machines/vm/default.nix) |
| Server configurations | [configurations/](../configurations/default.nix) |
| Shared base | [modules/common.nix](../modules/common.nix) |
| Services, packages, system settings | `modules/services/`, `modules/applications/`, `modules/system/` |
| Hardware and boot | `platforms/rpi/`, `platforms/vm/` |
| Physical RPi and SSD | [machines/rpi/](../machines/rpi/default.nix) |
| Public Nix outputs and composition entry point | [flake.nix](../flake.nix) |
| Reusable recipe composer, shared formatter and lint helper | [management/recipe.nix](../management/recipe.nix) |
| Physical system, recovery media and tool composition | [management/rpi/systems.nix](../management/rpi/systems.nix) |
| VM system, installation media and tool composition | [management/vm/systems.nix](../management/vm/systems.nix) |
| Local web UI backend and SPA | [management/ui/server.py](../management/ui/server.py), [cli_builders.py](../management/ui/cli_builders.py), [sessions.py](../management/ui/sessions.py), `management/ui/web/` |
| Registry and CLI | [management/deployment/](../management/deployment/default.nix) |
| CLI arguments, command names and help | [cli_args.py](../management/deployment/cli_args.py) |
| Shared VM adapters | [portable.py](../management/deployment/portable.py), [host_agent.py](../management/deployment/host_agent.py) |
| Host identity, ownership and filesystem checks | [host_backends/common.py](../management/deployment/host_backends/common.py) |
| Proxmox host operations | [host_backends/proxmox.py](../management/deployment/host_backends/proxmox.py) |
| VirtualBox host operations | [host_backends/virtualbox.py](../management/deployment/host_backends/virtualbox.py) |
| VMware host operations | [host_backends/vmware.py](../management/deployment/host_backends/vmware.py) |

Use the selected configuration for application-specific services and `modules/`
for shared behavior. Platforms handle boot, disks, drivers and guest support;
they do not choose application configurations. Declarations contain identity,
networking and resources.

`host_agent.py` coordinates the shared transfer and reset workflow; each module
in `host_backends/` owns its hypervisor commands. The RPC bundles these modules,
the network helpers and translations into memory over stdin. Remote hosts need
Python and their native hypervisor tools, without a NixBerry installation.

NixBerry has its own recipe and lock and works independently of notebook configuration.
Declaration directories track only loaders and ignore rules. Back up VM/RPi
declarations, `hosts.local.nix`, `admin.pub` and any ignored private configurations
separately. A commit of the public recipe does not include ignored configuration
files. Use `path:` inputs to include them without `git add`.
Empty inventory is valid; an unknown host is an error.

## Declared network facts

Shared service configurations can read `config.nixberry.network` on VM and RPi
systems without depending on `nixberry.vm` or `nixberry.rpi` implementation fields:

| Field | Meaning |
| --- | --- |
| `primaryInterface` | Declared management interface name, or `null` for a VM with dynamically discovered interfaces. |
| `interfaces.NAME` | Effective declared `name`, `mac`, `mode`, `address`, `gateway` and `dns`. |
| `networkdUnits.NAME` | The platform-generated networkd configuration key for that declared interface. |

These are read-only outputs. An address includes its IPv4 prefix; absent addresses
or gateways use an empty string. A secondary or spare interface may have mode
`disabled`; VM declarations also support `dhcp`. The map describes declared
physical/virtual adapters, rather than runtime-discovered VPN or container links.

For example, a configuration requiring a declared `lan0` can use:

```nix
{ config, lib, ... }:
let lan = config.nixberry.network.interfaces.lan0; in {
  services.adguardhome.settings.dns.bind_hosts = [
    "127.0.0.1" (builtins.head (lib.splitString "/" lan.address))
  ];
}
```

The requiring role should validate that `lan0` exists and has the expected mode.
Declare hardware identities and addresses in the target; use the common facts to
configure services. `networkdUnits` lets a role locate the correct generated unit
without hardcoding VM or physical platform file names. Preserve the platform's
MAC matching and management settings when adding role-specific routes.

VMs without an explicit `spec.networkAdapters` list have an empty map and a null
primary. Named VM adapters keep the first-adapter management contract across
QEMU/KVM (libvirt), Hyper-V, Proxmox VE, VirtualBox and VMware Workstation, for
image/ISO and online/offline variants. Named RPi adapters use the explicit
`network.primary`; their default gateway may belong to a different interface.
Target-specific named RPi RAM recovery exposes its bootstrap facts instead:
`network.recoveryInterface` uses DHCP and secondary adapters are disabled. The
target declaration and exported manifests retain the desired installed network.
See [VM adapters](vm-networking.md) and [RPi physical networking](rpi-recovery.md#named-physical-interfaces).
Ordinary RPi updates require the running network to match its declaration;
see [RPi network transitions](rpi-recovery.md#updating-network-declarations) before
changing interface names or converting a flat declaration to named adapters.

## Named configurations

Every target selects one `configuration`, defaulting to `default`.
This applies to VM/RPi updates, images, ISOs and export.

For example, create `configurations/web.nix`:

```nix
{ ... }:
{
  imports = [ ../modules/common.nix ];
  services.nginx.enable = true;
}
```

Import the common base, not another configuration. Open firewall ports as needed.
The flake attaches the platform automatically.

```sh
nixberry new-libvirt-vm vm-demo-web --configuration web
nixberry show vm-demo-web
nixberry plan vm-demo-web
nixberry reproduce vm-demo-web --apply
```

Create this example `web` module before using it. For an existing target,
edit its stored `configuration` and continue with `diff` and `update`.
`--configuration` only applies when creating declarations.

Names start with a lowercase letter and contain lowercase letters, digits and hyphens.
Larger configurations may use `configurations/web/default.nix`; a simultaneous
`web.nix` is an error. Put helper modules inside the directory.
Regular directory configurations may also be linked from another local repository.
For example, place `webconf/` beside the recipe and link it as
`configurations/web -> ../../webconf`. Keep a regular `default.nix` in that
directory; nested symlinks in linked configurations are rejected.
File symlinks are not configuration entries.

External modules can import the shared base and optional shell tools without a
checkout-relative path:

```nix
{ nixberryModules, pkgs, ... }:
{
  imports = [
    nixberryModules.common
    nixberryModules.emcx # Optional file manager and Bash wrapper.
    nixberryModules.hstr # Optional Ctrl+R history search.
  ];
  environment.systemPackages = with pkgs; [ htop tmux ];
}
```

The common base adds Git, `nvd` and `tmux` to the standard NixOS tools, and
enables default weekly Nix GC (`--delete-older-than 30d`), automatic store
optimisation and a `500M` systemd journal limit (each overridable via
`lib.mkDefault`). Each configuration owns its additional host packages through
`environment.systemPackages`. For a larger configuration, put this list in its
own `packages.nix` and import it from `default.nix`. Container packages remain
in the container's setup. The `default`, `router` and `retrogaming`
configurations also import [server-tools.nix](../modules/server-tools.nix)
for EMCX, HSTR, NixonCpp, dix, htop, btop and fastfetch.
To add a tool to one recipe, edit its configuration. To add it to all recipes
that select the console tools, edit `server-tools.nix`.

Use the project launcher for linked configurations. It captures the linked
directory into a temporary recipe before evaluating the CLI. Updates, direct
deployment tools and exports capture it again when freezing their recipe.
Git metadata and local build/cache files are excluded; uncommitted configuration
changes are included. Exports contain ordinary directories and need no access
to the original configuration repository. Scaffold writes still go to the
original recipe's inventory.

For linked configurations, an export preview captures a Nix source snapshot so
its displayed build command refers to a usable immutable path. It does not build
the image, create the bundle or contact a hypervisor.

Direct `nix ... path:.#...` commands cannot follow a symlink outside the flake
source tree. Use the launcher for operations or a regular exported recipe for
direct Nix evaluation/builds. Recipes without linked configurations keep the
same direct Nix interface and do not require materialization.

Listing an ordinary recipe's catalogue does not build systems:

```sh
nix eval --json path:.#nixberryConfigurations
```

Module content and ARM package availability are checked when evaluating/building
the selected system. Shared-base changes affect all configurations; a configuration
module affects only its users. Activation can restart services and change firewalls.
System rollback does not undo database migrations or application data changes.

### NixonCpp console tool

The [console tools module](../modules/server-tools.nix) includes
[NixonCpp](https://github.com/tomasmark79/NixonCpp) and its library from
the upstream flake, pinned by the recipe lock.

```sh
NixonCpp --help
NixonCpp
```

It runs manually, creates no service and opens no ports.
`--write2file` writes `application.log` in the working directory.

## Identity and keys

A filename determines the CLI target name. VM hostname defaults to `spec.name`;
override with `guestHostName`. Another copy needs a new declaration, UUID and MAC.
Keep them for subsequent management of the same VM.
New declarations use the supplied target name as `spec.name`, without adding a
prefix, on all five VM backends, for image and ISO deployment, online and offline.
Target names contain 1–40 lowercase letters, digits and hyphens, begin with a
letter and end with a letter or digit. Reserved Windows device names such as
`con`, `nul` and `com1` are rejected across backends. Existing declarations keep
their stored names. Ownership is verified through UUIDs and owner markers.

Prepare `admin.pub` before building media. A changed administrator key reaches a
running system only through `update`. Never put private keys in the recipe.
Remove hosts only after deleting or redirecting their declarations.

<a id="recept"></a>
<a id="recipe"></a>

## Immutable recipes and system generations

Deployment, export and updates use an immutable recipe snapshot.
If a declaration differs from the running CLI, rerun the operation;
the tool never silently switches targets. Temporary GC roots protect source
and built outputs throughout the operation.

Export includes this same snapshot as `recipe/`. It does not follow working-copy
changes and is not a copy of every Nix store dependency.
Create a new bundle for different settings.

`update --apply` verifies identity and disk installation, transfers the system
and activates it through `nixberry-update` with an explicit environment.
It then checks system and services. Interrupted SSH does not prove activation
stopped. `diffg` compares the highest retained generations, which need not be
the active and previously booted generations.

<a id="comparison-transfer"></a>

`diff` reads package paths, selected packages and closure sizes from the running
system over SSH and from the local build. Local `nvd` compares these metadata
snapshots through its `--nix-bin-dir` query interface. Its `running` and `recipe`
headers refer to temporary metadata directories; diagnostics show the actual
system paths. No running-system store paths or executable files are imported,
so unsigned builds do not require local daemon trust or signature exceptions.

The same procedure applies to all five VM backends and RPi, for installed image
and ISO systems and offline VM declarations managed through explicit guest SSH.
Target identity and installation are checked before reading metadata and the
active system is checked again before displaying the comparison. SSH requires
a known host key, including through jump hosts. The command does not write to
the target or activate a system. `diffg` continues to run `nvd` on the target.

<a id="diagnostika"></a>
<a id="diagnostics"></a>

## Diagnostics and storage

`doctor` checks identity, networking, services, blocks and inodes on `/`,
`/boot` and `/nix`. Usage at 90% is a warning; 98% is an error.
It does not build to confirm recipe consistency; `verify` does that.
See [commands and exit codes](cli.md#language-output-and-exit-codes).

`cleanup` is read-only. It protects the active, booted and default systems,
plus the highest retained generation different from the active one for rollback.
`review` means manual assessment; `unknown` means more information is needed.
Adding `closureBytes` does not estimate reclaimable space because dependencies are shared.

```sh
nixberry cleanup vm-demo-libvirt
nixberry cleanup --artifact-root /path/to/bundles --json
```

Inventory respects hypervisor and dedicated-storage boundaries.
Stopped VMware VMs outside that storage are not fully inventoried.
Thin-storage allocation may be unknown: `null` is not zero.
`--artifact-root` is repeatable; directory links are not followed and exports
with manifests are protected. Usage outside the inspected scope cannot be ruled out.

<a id="pamet"></a>
<a id="memory"></a>

## Memory and swap

The [swap module](../modules/system/swap.nix) uses zram with `zstd`,
capped at 2 GiB and at RAM size, priority 100.
Fallback disk swap is 8 GiB at priority 10: `/swapfile` on ext4,
or `/swap/swapfile` in the separate Btrfs swap subvolume.

Check on the server:

```sh
free -h
grep -E '^(MemTotal|MemFree|MemAvailable|Cached|SwapTotal|SwapFree):' /proc/meminfo
cat /proc/pressure/memory
swapon --show
zramctl
journalctl -b -u mkswap-swapfile.service
```

Creating a swap file on first boot can fill the filesystem cache, which a
hypervisor may count as used RAM. Distinguish `MemFree`, `Cached` and
`MemAvailable`. High cache with sufficient available memory and no pressure
does not itself prove RAM exhaustion.

## Shared applications

Extended Commander uses the pinned `emcx` input and the separate `mc-upstream`
source input. Update them with `nix flake update emcx mc-upstream --flake .`,
then update servers through the normal CLI. The `emcx` and `emcx-tests` packages
are exported for `x86_64-linux` and `aarch64-linux`.
User `~/.config/emcx/ini` overrides package defaults; existing MC configuration
is separate. The Bash `emcx` wrapper preserves the last visited directory;
the direct binary does not.
Wayland clipboard access requires a graphical session, not SSH alone.

[HSTR](../modules/applications/hstr/package.nix) opens history with `Ctrl+R` in
interactive Bash. Selecting inserts a command; Enter executes it.
History is synchronized before opening.
Refresh HSTR from the fork's `fix/history-scrolling` branch with
`nix flake update hstr-source --flake .`. The selected revision is recorded in
`flake.lock`.

The pinned `nixos-raspberrypi` and [boot module](../platforms/rpi/boot.nix)
select RPi kernel/firmware, independently of application input `unstable`.

<a id="media"></a>

## Nix outputs without deployment

From the recipe root, for an existing local declaration:

```sh
nix build --no-link --print-out-paths --no-write-lock-file path:.#nixberrySystems.vm-demo-libvirt.config.system.build.toplevel
nix build --no-link --print-out-paths --no-write-lock-file path:.#nixberryImages.vm-demo-libvirt
nix build --no-link --print-out-paths --no-write-lock-file path:.#nixberryInstallers.vm-demo-libvirt
```

`nixberryImages.TARGET` selects a VM disk or full RPi SD.
`nixberryInstallers.TARGET` selects the VM ISO under `iso/*.iso`.

`nixberryTools.TARGET` honors the declared method.
`nixberryToolsByMethod.image.TARGET` and `.iso.TARGET` explicitly select a variant.
Each online VM backend provides `probe/create/install/provision/reset`.
Libvirt uses `nixberry-vm-*` and `nixberry-libvirt-probe`;
others use `nixberry-BACKEND-*`. Standalone `.reset` needs no system or media.
Manifests distinguish `imagePath` and `isoPath`; the unused field is `null`.

Generic images have 32 GiB and the profile's default hostname:

| Platform | Disk package | ISO package |
| --- | --- | --- |
| QEMU/KVM (libvirt) | `nixberry-qemu-image` | `nixberry-installer` |
| Hyper-V | `nixberry-hyperv-image` | `nixberry-hyperv-installer` |
| Proxmox VE | `nixberry-proxmox-image` | `nixberry-proxmox-installer` |
| VirtualBox | `nixberry-virtualbox-image` | `nixberry-virtualbox-installer` |
| VMware Workstation | `nixberry-vmware-image` | `nixberry-vmware-installer` |

RPi provides `nixberry-rpi-installer` and `nixberry-rpi-network-installer`.
Use `export` to hand off a particular machine with its matching medium,
declaration, lock and instructions.

## Using NixBerry as a flake library

External repositories can consume NixBerry as a flake input through
`nixberry.lib.mkRecipe` without cloning or forking the NixBerry repository:

```nix
{
  inputs.nixberry.url = "github:tomasmark79/nixberry";

  outputs = { nixberry, ... }:
    nixberry.lib.mkRecipe {
      adminKeys = [ "ssh-ed25519 AAAA... admin@workstation" ];
      # Or pass adminKeyFile = ./admin.pub;
      hosts = { }; # Optional attribute set or path to a hosts file.
      configurations = { }; # Optional directory path or attrset merged over built-in roles.
      vmTargets = { }; # Attribute set or path (for example ./machines/vm).
      rpiTargets = { }; # Attribute set or path (for example ./machines/rpi).
    };
}
```

`mkRecipe` exposes the full set of NixBerry outputs (`nixberryDeployment`,
`nixberrySystems`, `nixberryImages`, `nixberryInstallers`, `nixberryTools`,
`nixberryConfigurations`, `nixberryMetadata`, `formatter` for `x86_64-linux`
and `aarch64-linux`, `packages`, and `apps` including `nixberry` and
`nixberry-ui`). RPi targets inherit recipe-level `adminKeyFile` or `adminKeys`
when they do not declare their own.

Initialize a minimal external recipe from the built-in template:

```sh
nix flake init -t github:tomasmark79/nixberry
```

The flake also exports `lib.mkNixLintCheck` (shared `statix` and `deadnix`
check helper for `x86_64-linux` and `aarch64-linux`) and reusable modules under
`nixosModules` (`common`, `server-tools`, `emcx`, `hstr`, `router`,
`retrogaming`).

A static browser-based recipe generator built on `lib.mkRecipe` lives in
[web/](../web/README.md).

## Testing and documentation maintenance

The [test guide](test-plan.md) separates isolated checks, builds, live deployment
and guest verification. Evidence from one layer does not prove another.

[VERSION](../VERSION) determines `nixberry --version`; it does not replace a
lockfile or exact system path.

[README](../README.md) is the entry guide, with English details in `docs/`.
Document current commands and limitations,
use `vm-demo-*` examples and read real inventory through `list`.
See [message conventions](messages.md) for English source strings and Czech catalogues.

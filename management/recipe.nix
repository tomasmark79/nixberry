# Reusable NixBerry recipe composer used by both NixBerry itself and external flakes.
{
  unstable,
  nixoncpp,
  emcx,
  hstrSource,
  disko,
  nixos-anywhere,
  nixos-raspberrypi,
}:
let
  lib = nixos-raspberrypi.inputs.nixpkgs.lib;
  vmPkgs = nixos-raspberrypi.inputs.nixpkgs.legacyPackages.x86_64-linux;
  version = lib.removeSuffix "\n" (builtins.readFile ../VERSION);
  deploymentSource = import ./deployment/source-package.nix { pkgs = vmPkgs; };
  uiPackage = import ./ui/package.nix { pkgs = vmPkgs; };
  mkFormatter =
    system:
    let
      pkgs = nixos-raspberrypi.inputs.nixpkgs.legacyPackages.${system};
    in
    pkgs.writeShellScriptBin "fmt" ''
      set -euo pipefail
      if [ "$#" -eq 0 ]; then
        set -- .
      fi
      ${pkgs.findutils}/bin/find "$@" -type f \
        -not -path '*/result/*' -not -path '*/.git/*' \
        -name '*.nix' -exec ${pkgs.nixfmt}/bin/nixfmt {} +
      ${pkgs.findutils}/bin/find "$@" -type f \
        -not -path '*/result/*' -not -path '*/.git/*' \
        -name '*.sh' -exec ${pkgs.shfmt}/bin/shfmt -ln bash -i 2 -w {} +
    '';
  mkNixLintCheck =
    {
      src,
      system ? "x86_64-linux",
      name ? "nix-lint",
      statixConfig ? "statix.toml",
    }:
    let
      pkgs = nixos-raspberrypi.inputs.nixpkgs.legacyPackages.${system};
    in
    pkgs.runCommand name
      {
        nativeBuildInputs = [
          pkgs.statix
          pkgs.deadnix
        ];
      }
      ''
        cp -r ${src} source
        chmod -R u+w source
        cd source
        if [ -n ${lib.escapeShellArg statixConfig} ] && [ -f ${lib.escapeShellArg statixConfig} ]; then
          statix check --config ${lib.escapeShellArg statixConfig} .
        else
          statix check .
        fi
        deadnix --fail --no-lambda-pattern-names .
        touch "$out"
      '';
  loadAttrOrPath =
    value:
    if builtins.isPath value then
      import value
    else if builtins.isAttrs value then
      value
    else
      throw "NixBerry recipe inputs must be an attribute set or a path.";
  mkRecipe =
    {
      adminKeyFile ? null,
      adminKeys ? [ ],
      hosts ? { },
      vmTargets ? { },
      rpiTargets ? { },
      configurations ? { },
      includeBuiltinConfigurations ? true,
    }:
    let
      resolvedHosts = loadAttrOrPath hosts;
      resolvedVmTargets = loadAttrOrPath vmTargets;
      resolvedRpiTargets = builtins.mapAttrs (_: import ./rpi/normalize-target.nix) (
        loadAttrOrPath rpiTargets
      );
      resolvedConfigurations = import ./deployment/load-configurations.nix {
        directories =
          lib.optional includeBuiltinConfigurations ../configurations
          ++ lib.optional (builtins.isPath configurations) configurations;
        extraModules = if builtins.isAttrs configurations then configurations else { };
      };
      deployment = import ./deployment/mk-registry.nix {
        hosts = resolvedHosts;
        vmInstances = resolvedVmTargets;
        rpiTargets = resolvedRpiTargets;
        configurations = resolvedConfigurations;
      };
      rpi = import ./rpi/systems.nix {
        inherit
          lib
          vmPkgs
          unstable
          emcx
          hstrSource
          nixoncpp
          disko
          nixos-raspberrypi
          adminKeyFile
          adminKeys
          ;
        configurations = resolvedConfigurations;
        rpiTargets = resolvedRpiTargets;
      };
      vm = import ./vm/systems.nix {
        inherit
          lib
          vmPkgs
          unstable
          emcx
          hstrSource
          nixoncpp
          disko
          deployment
          adminKeyFile
          adminKeys
          ;
        configurations = resolvedConfigurations;
      };
      inherit (rpi)
        rpiSystems
        rpiDiskTools
        rpiRecoveries
        rpiInstaller
        rpiNetworkInstaller
        rpiTools
        ;
      inherit (vm)
        defaultVmSystems
        genericInstallers
        vmSystems
        vmInstallers
        mkVmTools
        vmTools
        mkVmImage
        mkHypervImage
        mkPortableImage
        vmImages
        ;
      images =
        vmImages // builtins.mapAttrs (_: _: rpiInstaller.config.system.build.sdImage) resolvedRpiTargets;
      deploymentTools = import ./deployment/package.nix {
        pkgs = vmPkgs;
        registry = deployment;
      };
      baseSystems = {
        nixberry-libvirt = defaultVmSystems.libvirt;
        nixberry-vmware = defaultVmSystems.vmware;
        nixberry-virtualbox = defaultVmSystems.virtualbox;
        nixberry-proxmox = defaultVmSystems.proxmox;
        nixberry-hyperv = defaultVmSystems.hyperv;
        nixberry-installer = genericInstallers.libvirt;
        nixberry-hyperv-installer = genericInstallers.hyperv;
        nixberry-rpi-installer = rpiInstaller;
      };
      # Direct libvirt outputs remain available; every backend has nixberrySystems.TARGET.
      namedVmSystems = lib.mapAttrs' (name: system: lib.nameValuePair "nixberry-libvirt-${name}" system) (
        lib.filterAttrs (name: _: deployment.instances.${name}.backend == "libvirt") vmSystems
      );
      namedRecoveries = lib.mapAttrs' (
        name: system: lib.nameValuePair "nixberry-rpi-recovery-${name}" system
      ) rpiRecoveries;
      allSystems = baseSystems // rpiSystems // namedVmSystems // namedRecoveries;
    in
    assert
      builtins.length (builtins.attrNames allSystems) == builtins.length (builtins.attrNames baseSystems)
      + builtins.length (builtins.attrNames rpiSystems)
      + builtins.length (builtins.attrNames namedVmSystems)
      + builtins.length (builtins.attrNames namedRecoveries)
      || throw "The target name conflicts with a system profile name.";
    {
      nixberryDeployment = deployment;
      # Unified verify/export outputs never select a first or fixed instance.
      nixberrySystems = rpiSystems // vmSystems;
      nixberryConfigurations = builtins.attrNames resolvedConfigurations.modules;
      nixberryMetadata = {
        inherit version;
        backends = [
          "rpi"
          "libvirt"
          "hyperv"
          "proxmox"
          "virtualbox"
          "vmware"
        ];
        vmBackends = [
          "libvirt"
          "hyperv"
          "proxmox"
          "virtualbox"
          "vmware"
        ];
        configurations = builtins.attrNames resolvedConfigurations.modules;
        filesystems = [
          "ext4"
          "btrfs"
        ];
        deploymentMethods = [
          "image"
          "iso"
        ];
        securityModes = [
          "none"
          "luks"
        ];
      };
      nixberryImages = images;
      nixberryImageBuilders = builtins.mapAttrs (
        name: target:
        (vmSystems.${name}.extendModules {
          modules = [
            ./vm/image.nix
            { disko.devices.disk.system.imageSize = "${toString target.spec.diskGiB}G"; }
          ];
        }).config.system.build.diskoImagesScript
      ) deployment.instances;
      nixberryTools = vmTools;
      nixberryToolsByMethod = {
        image = mkVmTools "image";
        iso = mkVmTools "iso";
      };
      nixberryInstallers = builtins.mapAttrs (
        _: installer: installer.config.system.build.isoImage
      ) vmInstallers;
      nixberryRpiRecoveries = rpiRecoveries;
      nixberryRpiDiskTools = rpiDiskTools;
      nixosConfigurations = allSystems;
      packages.x86_64-linux = {
        inherit (emcx.packages.x86_64-linux) emcx emcx-tests;
        hstr = vmPkgs.callPackage ../modules/applications/hstr/package.nix { inherit hstrSource; };
        nixberry = deploymentTools;
        nixberry-source = deploymentSource;
        nixberry-ui = uiPackage;
        nixberry-qemu-image = mkVmImage defaultVmSystems.libvirt 32;
        nixberry-hyperv-image = mkHypervImage defaultVmSystems.hyperv 32;
        nixberry-proxmox-image = mkVmImage defaultVmSystems.proxmox 32;
        nixberry-virtualbox-image = mkPortableImage "virtualbox" defaultVmSystems.virtualbox 32;
        nixberry-vmware-image = mkPortableImage "vmware" defaultVmSystems.vmware 32;
        nixberry-images = vmPkgs.linkFarm "nixberry-images" (
          lib.mapAttrsToList (name: path: { inherit name path; }) images
        );
        nixberry-installer = genericInstallers.libvirt.config.system.build.isoImage;
        nixberry-hyperv-installer = genericInstallers.hyperv.config.system.build.isoImage;
        nixberry-proxmox-installer = genericInstallers.proxmox.config.system.build.isoImage;
        nixberry-virtualbox-installer = genericInstallers.virtualbox.config.system.build.isoImage;
        nixberry-vmware-installer = genericInstallers.vmware.config.system.build.isoImage;
        nixberry-rpi-installer = rpiInstaller.config.system.build.sdImage;
        nixberry-rpi-network-installer = rpiNetworkInstaller.config.system.build.sdImage;
        nixberry-rpi-tools = rpiTools;
        nixberry-rpi-recoveries = vmPkgs.linkFarm "nixberry-rpi-recoveries" (
          lib.mapAttrsToList (name: system: {
            inherit name;
            path = system.config.system.build.kexecTree;
          }) rpiRecoveries
        );
        nixos-anywhere = nixos-anywhere.packages.x86_64-linux.default;
      };
      packages.aarch64-linux = {
        hstr =
          nixos-raspberrypi.inputs.nixpkgs.legacyPackages.aarch64-linux.callPackage
            ../modules/applications/hstr/package.nix
            { inherit hstrSource; };
        emcx = emcx.packages.aarch64-linux.emcx;
        emcx-tests = emcx.packages.aarch64-linux.emcx-tests;
        nixberry-rpi-local-tools = builtins.head (
          builtins.filter (
            package: (package.name or "") == "nixberry-install-local"
          ) rpiInstaller.config.environment.systemPackages
        );
      };
      formatter = lib.genAttrs [
        "x86_64-linux"
        "aarch64-linux"
      ] mkFormatter;
      apps.x86_64-linux = {
        nixberry-source = {
          type = "app";
          program = "${deploymentSource}/bin/nixberry-source";
        };
        nixberry = {
          type = "app";
          program = "${deploymentTools}/bin/nixberry";
        };
        nixberry-ui = {
          type = "app";
          program = "${uiPackage}/bin/nixberry-ui";
        };
        nixberry-rpi-install = {
          type = "app";
          program = "${rpiTools.install}/bin/nixberry-rpi-install";
        };
        nixberry-rpi-recovery-test = {
          type = "app";
          program = "${rpiTools.recoveryTest}/bin/nixberry-rpi-recovery-test";
        };
      };
    };
  mkRpiCheck =
    name: target:
    let
      rpi = import ./rpi/systems.nix {
        inherit
          lib
          vmPkgs
          unstable
          emcx
          hstrSource
          nixoncpp
          disko
          nixos-raspberrypi
          ;
        configurations = import ./deployment/configurations.nix;
        rpiTargets = { };
      };
      system = rpi.mkRpi target;
    in
    {
      inherit system;
      manifest = rpi.mkRpiManifest name target system;
    };
in
{
  inherit mkRecipe mkRpiCheck mkNixLintCheck;
}

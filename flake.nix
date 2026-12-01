{
  description = "NixBerry — declarative NixOS server deployment and management for VMs and Raspberry Pi 5";

  inputs = {
    # nixos-anywhere uses the same revision as the installation SD.
    nixpkgs.url = "github:NixOS/nixpkgs/7a0f122f5090cf4c2ade2a13a0e229d4e19ba71f";
    # Selected applications may use unstable independently of the system base.
    unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
    # Upstream package; dependencies share the pinned NixBerry base.
    nixoncpp = {
      url = "github:tomasmark79/nixoncpp?dir=nix";
      inputs.nixpkgs.follows = "nixos-raspberrypi/nixpkgs";
      inputs.nixpkgs-wasm.follows = "nixos-raspberrypi/nixpkgs";
    };
    emcx = {
      url = "github:tomasmark79/emcx";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.mc-upstream.follows = "mc-upstream";
    };
    mc-upstream = {
      url = "github:MidnightCommander/mc/master";
      flake = false;
    };
    hstr-source = {
      url = "github:tomasmark79/hstr?ref=fix/history-scrolling";
      flake = false;
    };
    # Updates follow main; flake.lock pins the exact revision in use.
    nixos-raspberrypi.url = "github:nvmd/nixos-raspberrypi/main";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nixos-anywhere = {
      url = "github:nix-community/nixos-anywhere/main";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.disko.follows = "disko";
    };
  };

  outputs =
    {
      nixpkgs,
      unstable,
      nixoncpp,
      emcx,
      hstr-source,
      disko,
      nixos-anywhere,
      nixos-raspberrypi,
      ...
    }:
    let
      lib = nixos-raspberrypi.inputs.nixpkgs.lib;
      vmPkgs = nixos-raspberrypi.inputs.nixpkgs.legacyPackages.x86_64-linux;
      hstrSource = hstr-source;
      deployment = import ./management/deployment;
      configurations = import ./management/deployment/configurations.nix;
      rpiTargets = import ./machines/rpi;
      rpi = import ./management/rpi/systems.nix {
        inherit
          lib
          vmPkgs
          configurations
          unstable
          emcx
          hstrSource
          nixoncpp
          disko
          nixos-raspberrypi
          rpiTargets
          ;
      };
      vm = import ./management/vm/systems.nix {
        inherit
          lib
          vmPkgs
          configurations
          unstable
          emcx
          hstrSource
          nixoncpp
          disko
          deployment
          ;
      };
      inherit (rpi)
        mkRpi
        mkRpiManifest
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
      images = vmImages // builtins.mapAttrs (_: _: rpiInstaller.config.system.build.sdImage) rpiTargets;
      deploymentSource = import ./management/deployment/source-package.nix { pkgs = vmPkgs; };
      deploymentTools = import ./management/deployment/package.nix {
        pkgs = vmPkgs;
      };
      uiPackage = import ./management/ui/package.nix { pkgs = vmPkgs; };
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
      checks.x86_64-linux.router = import ./tests/router.nix {
        pkgs = vmPkgs;
        inherit emcx hstrSource nixoncpp;
      };
      checks.x86_64-linux.retrogaming = import ./tests/retrogaming.nix {
        pkgs = vmPkgs;
        inherit emcx hstrSource nixoncpp;
      };
      checks.x86_64-linux.snapshots = import ./tests/snapshots.nix { pkgs = vmPkgs; };
      checks.x86_64-linux.restic-restore = import ./tests/restic-restore.nix { pkgs = vmPkgs; };
      checks.x86_64-linux.restic-backup = import ./tests/restic-backup.nix { pkgs = vmPkgs; };
      checks.x86_64-linux.restore-preparation = import ./tests/restore-preparation.nix { pkgs = vmPkgs; };
      checks.x86_64-linux.restore-publication = import ./tests/restore-publication.nix { pkgs = vmPkgs; };
      checks.x86_64-linux.dosbox-pure = import ./tests/dosbox-pure.nix { pkgs = vmPkgs; };
      checks.aarch64-linux.dosbox-pure = import ./tests/dosbox-pure.nix {
        pkgs = nixos-raspberrypi.inputs.nixpkgs.legacyPackages.aarch64-linux;
      };
      checks.x86_64-linux.rpi-local-ssd =
        let
          target = (import ./examples/rpi.nix) // {
            diskSerial = "SSD-TEST";
            rootGiB = 8;
            adminKeyFile = vmPkgs.writeText "rpi-test-admin.pub" "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA test-only\n";
          };
          system = mkRpi target;
          manifest = mkRpiManifest "rpi-demo" target system;
        in
        import ./management/rpi/disk-install-test.nix {
          pkgs = vmPkgs;
          target = manifest;
          installer = import ./management/rpi/disk-package.nix {
            pkgs = vmPkgs;
            target = manifest;
            inherit system disko;
          };
        };
      nixberryConfigurations = builtins.attrNames configurations.modules;
      nixberryImages = images;
      nixberryImageBuilders = builtins.mapAttrs (
        name: target:
        (vmSystems.${name}.extendModules {
          modules = [
            ./management/vm/image.nix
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
      nixosConfigurations = allSystems;
      devShells.x86_64-linux.ci = vmPkgs.mkShellNoCC {
        packages = with vmPkgs; [
          actionlint
          bash
          gettext
          git
          jq
          libxml2.bin
          nvd
          openssh
          powershell
          python3
          ruff
          shellcheck
        ];
      };
      nixberryRpiDiskTools = rpiDiskTools;
      packages.x86_64-linux = {
        inherit (emcx.packages.x86_64-linux) emcx emcx-tests;
        hstr = vmPkgs.callPackage ./modules/applications/hstr/package.nix { inherit hstrSource; };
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
      packages.aarch64-linux.hstr =
        nixos-raspberrypi.inputs.nixpkgs.legacyPackages.aarch64-linux.callPackage
          ./modules/applications/hstr/package.nix
          { inherit hstrSource; };
      packages.aarch64-linux.emcx = emcx.packages.aarch64-linux.emcx;
      packages.aarch64-linux.emcx-tests = emcx.packages.aarch64-linux.emcx-tests;
      packages.aarch64-linux.nixberry-rpi-local-tools = builtins.head (
        builtins.filter (
          package: (package.name or "") == "nixberry-install-local"
        ) rpiInstaller.config.environment.systemPackages
      );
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
}

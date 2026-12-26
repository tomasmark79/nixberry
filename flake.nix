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
      vmPkgs = nixos-raspberrypi.inputs.nixpkgs.legacyPackages.x86_64-linux;
      hstrSource = hstr-source;
      recipeLib = import ./management/recipe.nix {
        inherit
          unstable
          nixoncpp
          emcx
          hstrSource
          disko
          nixos-anywhere
          nixos-raspberrypi
          ;
      };
      selfRecipe = recipeLib.mkRecipe {
        adminKeyFile = ./admin.pub;
        hosts = import ./hosts.nix;
        vmTargets = import ./machines/vm;
        rpiTargets = import ./machines/rpi;
        configurations = ./configurations;
        includeBuiltinConfigurations = false;
      };
    in
    selfRecipe
    // {
      lib = {
        inherit (recipeLib) mkRecipe;
      };
      nixosModules = {
        common = ./modules/common.nix;
        server-tools = ./modules/server-tools.nix;
        emcx = ./modules/applications/emcx;
        hstr = ./modules/applications/hstr;
        router = ./modules/services/router.nix;
        retrogaming = ./modules/applications/retrogaming;
      };
      templates.default = {
        path = ./templates/default;
        description = "External NixBerry recipe flake using nixberry.lib.mkRecipe";
      };
      formatter.x86_64-linux = vmPkgs.writeShellScriptBin "fmt" ''
        set -euo pipefail
        if [ "$#" -eq 0 ]; then
          set -- .
        fi
        ${vmPkgs.findutils}/bin/find "$@" -type f \
          -not -path '*/result/*' -not -path '*/.git/*' \
          -name '*.nix' -exec ${vmPkgs.nixfmt}/bin/nixfmt {} +
        ${vmPkgs.findutils}/bin/find "$@" -type f \
          -not -path '*/result/*' -not -path '*/.git/*' \
          -name '*.sh' -exec ${vmPkgs.shfmt}/bin/shfmt -ln bash -i 2 -w {} +
      '';
      checks.x86_64-linux = {
        nix-lint =
          vmPkgs.runCommand "nixberry-nix-lint"
            {
              nativeBuildInputs = [
                vmPkgs.statix
                vmPkgs.deadnix
              ];
            }
            ''
              cp -r ${./.} source
              chmod -R u+w source
              cd source
              statix check --config statix.toml .
              deadnix --fail --no-lambda-pattern-names .
              touch "$out"
            '';
        router = import ./tests/router.nix {
          pkgs = vmPkgs;
          inherit emcx hstrSource nixoncpp;
        };
        retrogaming = import ./tests/retrogaming.nix {
          pkgs = vmPkgs;
          inherit emcx hstrSource nixoncpp;
        };
        snapshots = import ./tests/snapshots.nix { pkgs = vmPkgs; };
        restic-restore = import ./tests/restic-restore.nix { pkgs = vmPkgs; };
        restic-backup = import ./tests/restic-backup.nix { pkgs = vmPkgs; };
        restore-preparation = import ./tests/restore-preparation.nix { pkgs = vmPkgs; };
        restore-publication = import ./tests/restore-publication.nix { pkgs = vmPkgs; };
        dosbox-pure = import ./tests/dosbox-pure.nix { pkgs = vmPkgs; };
        rpi-local-ssd =
          let
            target = (import ./examples/rpi.nix) // {
              diskSerial = "SSD-TEST";
              rootGiB = 8;
              adminKeyFile = vmPkgs.writeText "rpi-test-admin.pub" "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA test-only\n";
            };
            rpiCheck = recipeLib.mkRpiCheck "rpi-demo" target;
            inherit (rpiCheck) system manifest;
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
      };
      checks.aarch64-linux.dosbox-pure = import ./tests/dosbox-pure.nix {
        pkgs = nixos-raspberrypi.inputs.nixpkgs.legacyPackages.aarch64-linux;
      };
      devShells.x86_64-linux.ci = vmPkgs.mkShellNoCC {
        packages = with vmPkgs; [
          actionlint
          bash
          deadnix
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
          statix
        ];
      };
    };
}

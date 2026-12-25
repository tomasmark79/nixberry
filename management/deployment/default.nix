import ./mk-registry.nix {
  hosts = import ../../hosts.nix;
  vmInstances = import ../../machines/vm;
  rpiTargets = builtins.mapAttrs (_: import ../rpi/normalize-target.nix) (import ../../machines/rpi);
  configurations = import ./configurations.nix;
}

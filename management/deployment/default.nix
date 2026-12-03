import ./mk-registry.nix {
  hosts = import ../../hosts.nix;
  vmInstances = import ../../machines/vm;
  rpiTargets = import ../../machines/rpi;
  configurations = import ./configurations.nix;
}

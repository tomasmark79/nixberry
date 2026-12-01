{ pkgs, ... }:
{
  imports = [
    ../modules/common.nix
    ../modules/server-tools.nix
  ];

  # Additional host tools belong to this configuration.
  environment.systemPackages = with pkgs; [
    ghidra
    radare2
    cutter
    imhex
    gdb
    strace
    ltrace
  ];
}

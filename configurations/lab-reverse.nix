# Default NixBerry server assembled from shared modules.
{ pkgs, ... }:
{
  imports = [
    ./default.nix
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

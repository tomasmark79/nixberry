# Raspberry Pi 5 GNOME development workstation configuration.
{ ... }:
{
  imports = [
    ../../modules/common.nix
    ./memory.nix
    ./user.nix
    ./desktop.nix
    ./desktop-compare.nix
    ./remote-desktop.nix
    ./applications.nix
  ];

  # Keep the 64 GiB SSD store bounded during iterative workstation experiments.
  nix.settings.auto-optimise-store = true;
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };
}

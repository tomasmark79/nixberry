# Raspberry Pi 5 XFCE development workstation configuration.
{ ... }:
{
  imports = [
    ../../modules/common.nix
    ./memory.nix
    ./user.nix
    ./desktop.nix
    ./remote-desktop.nix
    ./applications.nix
    ./development.nix
  ];

  # Keep the 64 GiB SSD store bounded during iterative workstation experiments.
  nix.settings.auto-optimise-store = true;
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };
}

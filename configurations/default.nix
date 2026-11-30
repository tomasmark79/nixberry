# Default NixBerry server assembled from shared modules.
{ pkgs, nixoncpp, ... }:
{
  imports = [
    ../modules/common.nix
    ../modules/applications/emcx
    ../modules/applications/hstr
  ];

  # Additional host tools belong to this configuration.
  environment.systemPackages = [
    nixoncpp.packages.${pkgs.stdenv.hostPlatform.system}.default
  ];
}

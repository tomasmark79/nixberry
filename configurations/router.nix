# A useful first server: an independent two-interface router with AdGuard Home.
{ pkgs, ... }:
{
  imports = [
    ./default.nix
    ../modules/services/router.nix
  ];

  # Host tools; router services declare their own runtime dependencies.
  environment.systemPackages = with pkgs; [
    htop
    tmux
  ];
}

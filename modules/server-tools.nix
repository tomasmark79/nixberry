# Console tools shared by configurations that select them.
{ pkgs, nixoncpp, ... }:
{
  imports = [
    ./applications/emcx
    ./applications/hstr
  ];

  environment.systemPackages = with pkgs; [
    nixoncpp.packages.${pkgs.stdenv.hostPlatform.system}.default
    tmux
    htop
    btop
    fastfetch
  ];
}

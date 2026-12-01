{ pkgs, ... }:
{
  imports = [
    ../modules/common.nix
    ../modules/server-tools.nix
  ];

  # Additional host tools belong to this configuration.
  environment.systemPackages = with pkgs; [
    lynis
    yara
    clamav
    nikto
    suricata
    trivy
  ];
}

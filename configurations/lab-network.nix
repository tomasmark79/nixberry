# Default NixBerry server assembled from shared modules.
{ pkgs, ... }:
{
  imports = [
    ./default.nix
  ];

  # Additional host tools belong to this configuration.
  environment.systemPackages = with pkgs; [
    wireshark-cli
    nmap
    iperf3
    mtr
    tcpdump
    ethtool
    termshark
    netcat
  ];
}

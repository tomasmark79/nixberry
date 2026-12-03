# wireshark-cli nmap iperf3 mtr tcpdump ethtool termshark netcat iptraf-ng
{ pkgs, ... }:
{
  imports = [
    ../modules/common.nix
    ../modules/server-tools.nix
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
    iptraf-ng
  ];
}

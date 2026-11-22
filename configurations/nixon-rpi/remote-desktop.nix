# Remote desktop firewall rules for native Plasma Wayland (krdp) / GNOME RDP,
# restricted to the local LAN and home WireGuard VPN.
{ ... }:
{
  # Port 3389 is left free for KDE Plasma's native Wayland RDP server (krdp)
  # or GNOME Remote Desktop, reachable only from LAN and home VPN.
  networking.firewall.extraCommands = ''
    for source in 192.168.79.0/24 10.99.99.0/24; do
      iptables -A nixos-fw -s "$source" -p tcp --dport 3389 -j nixos-fw-accept
      iptables -A nixos-fw -s "$source" -p udp --dport 3389 -j nixos-fw-accept
    done
  '';
}

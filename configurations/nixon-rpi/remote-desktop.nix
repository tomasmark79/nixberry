# Remote desktop access over RDP restricted to local LAN and home VPN.
{ pkgs, ... }:
{
  # Always-available headless RDP session (works without an attached monitor or
  # active local login in GDM). Connects as user `tomas` with an XFCE session.
  services.xrdp = {
    enable = true;
    port = 3389;
    defaultWindowManager = "${pkgs.xfce4-session}/bin/startxfce4";
    audio.enable = true;
    openFirewall = false;
  };

  # Restrict RDP (3389 for xrdp, 3390 optional for Plasma/GNOME live session
  # sharing) to the local LAN and home WireGuard VPN.
  networking.firewall.extraCommands = ''
    for source in 192.168.79.0/24 10.99.99.0/24; do
      for port in 3389 3390; do
        iptables -A nixos-fw -s "$source" -p tcp --dport "$port" -j nixos-fw-accept
        iptables -A nixos-fw -s "$source" -p udp --dport "$port" -j nixos-fw-accept
      done
    done
  '';
}

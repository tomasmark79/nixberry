# Additional desktop environments and Wayland compositors for side-by-side 4K
# responsiveness testing on Raspberry Pi 5 (selectable from GDM login screen).
{ lib, pkgs, ... }:
{
  # 1. labwc (lightweight wlroots stacking compositor, same base as RPi OS)
  services.displayManager.sessionPackages = [ pkgs.labwc ];
  environment.systemPackages = [ pkgs.labwc ];

  # Minimal usable labwc defaults: top bar, launcher and terminal shortcuts.
  environment.etc."xdg/labwc/autostart".text = ''
    waybar >/dev/null 2>&1 &
  '';
  environment.etc."xdg/labwc/rc.xml".text = ''
    <?xml version="1.0"?>
    <labwc_config>
      <keyboard>
        <default />
        <keybind key="W-Return">
          <action name="Execute" command="foot" />
        </keybind>
        <keybind key="W-t">
          <action name="Execute" command="foot" />
        </keybind>
        <keybind key="W-d">
          <action name="Execute" command="fuzzel" />
        </keybind>
        <keybind key="A-space">
          <action name="Execute" command="fuzzel" />
        </keybind>
      </keyboard>
    </labwc_config>
  '';
  environment.etc."xdg/labwc/menu.xml".text = ''
    <?xml version="1.0" encoding="UTF-8"?>
    <openbox_menu>
      <menu id="root-menu" label="">
        <item label="Terminal (foot)"><action name="Execute" command="foot" /></item>
        <item label="Launcher (fuzzel)"><action name="Execute" command="fuzzel" /></item>
        <item label="Firefox"><action name="Execute" command="firefox" /></item>
        <item label="Chromium"><action name="Execute" command="chromium" /></item>
        <item label="VS Code"><action name="Execute" command="code" /></item>
        <item label="Display settings (wdisplays)"><action name="Execute" command="wdisplays" /></item>
        <item label="Reconfigure"><action name="Reconfigure" /></item>
        <item label="Exit"><action name="Exit" /></item>
      </menu>
    </openbox_menu>
  '';

  # 2. Sway (lightweight wlroots tiling Wayland compositor)
  programs.sway = {
    enable = true;
    wrapperFeatures.gtk = true;
    extraPackages = with pkgs; [
      waybar
      fuzzel
      foot
      wlr-randr
      wdisplays
      swaylock
      swayidle
      mako
    ];
  };

  # 3. XFCE (classic lightweight desktop on X11)
  services.xserver.desktopManager.xfce.enable = true;

  # 4. KDE Plasma 6 (full modern Wayland/X11 desktop)
  services.desktopManager.plasma6.enable = true;

  # Keep GDM as the single display manager and preserve systemd-networkd.
  services.displayManager.gdm.enable = lib.mkForce true;
  networking.networkmanager.enable = lib.mkForce false;
  # Resolve conflict between GNOME and Plasma 6 ssh-askpass definitions.
  programs.ssh.askPassword = lib.mkForce "${pkgs.kdePackages.ksshaskpass}/bin/ksshaskpass";
}

# Desktop applications for the Raspberry Pi 5 workstation.
{ pkgs, ... }:
{
  # Run Chromium and Electron apps natively on Wayland and keep Firefox on Wayland.
  environment.sessionVariables = {
    MOZ_ENABLE_WAYLAND = "1";
    NIXOS_OZONE_WL = "1";
    ELECTRON_OZONE_PLATFORM_HINT = "wayland";
  };

  environment.systemPackages = with pkgs; [
    firefox
    chromium
  ];
}

# Desktop applications for the Raspberry Pi 5 workstation.
{ pkgs, ... }:
{
  # Run Chromium and Electron apps natively on Wayland and keep Firefox on Wayland.
  environment.sessionVariables = {
    MOZ_ENABLE_WAYLAND = "1";
    NIXOS_OZONE_WL = "1";
    ELECTRON_OZONE_PLATFORM_HINT = "wayland";
  };

  # Force hardware WebRender and Wayland DMABUF on RPi5 V3D 7.1 so Firefox
  # does not fall back to software compositing.
  programs.firefox = {
    enable = true;
    preferences = {
      "gfx.webrender.all" = true;
      "widget.dmabuf.force-enabled" = true;
    };
  };

  environment.systemPackages = [
    # Broadcom V3D is often software-fallback blocklisted in Chromium; enable
    # Wayland Ozone and GPU rasterization explicitly in the launcher wrapper.
    (pkgs.chromium.override {
      commandLineArgs = [
        "--ozone-platform-hint=auto"
        "--ignore-gpu-blocklist"
        "--enable-gpu-rasterization"
        "--enable-zero-copy"
      ];
    })
  ];
}

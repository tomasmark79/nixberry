# Base GNOME desktop, graphics, audio, Bluetooth and fonts for Raspberry Pi 5.
{ lib, pkgs, ... }:
{
  hardware.graphics.enable = true;
  hardware.bluetooth.powerOnBoot = true;

  # Reserve contiguous DMA memory via the RPi5 vc4-kms-v3d DT overlay rather
  # than the kernel cmdline (cma= fails under RPi5's numa=fake=8 layout).
  hardware.raspberry-pi.config.all.dt-overlays.vc4-kms-v3d.params = {
    cma-384 = {
      enable = true;
      value = null;
    };
  };

  # GTK4's default Vulkan backend hits VK_ERROR_OUT_OF_POOL_MEMORY on RPi5 v3dv;
  # ngl uses hardware V3D OpenGL cleanly. Pin Vulkan ICD to Broadcom to avoid
  # probing unrelated AMD/Intel drivers on every app launch.
  environment.sessionVariables = {
    GSK_RENDERER = "ngl";
    VK_ICD_FILENAMES = "/run/opengl-driver/share/vulkan/icd.d/broadcom_icd.aarch64.json";
  };

  # Keep networking under NixBerry's systemd-networkd declaration; GNOME enables
  # NetworkManager by default, which would compete for wan0/lan0.
  networking.networkmanager.enable = false;

  # Display manager and GNOME desktop. Setting services.xserver.enable also
  # activates the RPi5 VC4 display and Bluetooth platform modules by default.
  services.xserver.enable = true;
  services.displayManager.gdm.enable = true;
  services.desktopManager.gnome = {
    enable = true;
    sessionPath = [ pkgs.gtk3 ];
  };

  # Avoid killing an active desktop session during online nixberry updates.
  systemd.services.display-manager = {
    restartIfChanged = false;
    stopIfChanged = false;
  };
  systemd.user.services."org.gnome.Shell@" = {
    restartIfChanged = false;
    stopIfChanged = false;
    environment.PATH = lib.mkForce null;
  };
  systemd.user.services."gnome-session-manager@" = {
    restartIfChanged = false;
    stopIfChanged = false;
    environment.PATH = lib.mkForce null;
  };

  environment.gnome.excludePackages = with pkgs; [
    gnome-tour
    totem
  ];

  # Keyboard layouts (US + Czech QWERTY) for initial bring-up.
  services.xserver.xkb = {
    layout = "us,cz";
    variant = ",qwerty";
    options = "grp:alt_shift_toggle,eurosign:e,caps:escape";
  };

  # PipeWire audio with Bluetooth quality enhancements.
  security.rtkit.enable = true;
  services.pipewire = {
    enable = true;
    alsa.enable = true;
    pulse.enable = true;
    wireplumber.extraConfig.bluetoothEnhancements = {
      "monitor.bluez.properties" = {
        "bluez5.enable-sbc-xq" = true;
        "bluez5.enable-msbc" = true;
        "bluez5.enable-hw-volume" = true;
      };
    };
  };

  fonts.packages = with pkgs; [
    dejavu_fonts
    noto-fonts
    noto-fonts-color-emoji
    nerd-fonts.symbols-only
  ];

  environment.systemPackages = with pkgs; [
    gnome-tweaks
    gnome-extension-manager
    ffmpegthumbnailer
    libheif
    mesa-demos
    vulkan-tools
  ];
}

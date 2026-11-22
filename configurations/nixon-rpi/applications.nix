# Core desktop and CLI applications for the Raspberry Pi 5 workstation.
{ lib, pkgs, ... }:
{
  imports = [
    ../../modules/applications/emcx
    ../../modules/applications/hstr
  ];

  # Keep the unfree exception local to Visual Studio Code.
  nixpkgs.config.allowUnfreePredicate =
    package:
    builtins.elem (lib.getName package) [
      "vscode"
    ];

  # Run Chromium and Electron apps (including VS Code) natively on Wayland and
  # keep Firefox on Wayland.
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

  programs.direnv = {
    enable = true;
    nix-direnv.enable = true;
  };

  # Allow dynamically linked language servers and VS Code extensions to run.
  programs.nix-ld.enable = true;

  environment.systemPackages = with pkgs; [
    # Broadcom V3D is often software-fallback blocklisted in Chromium; enable
    # Wayland Ozone and GPU rasterization explicitly in the launcher wrapper.
    (chromium.override {
      commandLineArgs = [
        "--ozone-platform-hint=auto"
        "--ignore-gpu-blocklist"
        "--enable-gpu-rasterization"
        "--enable-zero-copy"
      ];
    })

    # Editor and password / clipboard integration.
    vscode
    neovim
    keepassxc
    libsecret
    wl-clipboard

    # Core CLI & git workflow.
    git
    git-lfs
    gh
    ripgrep
    fd
    jq
    btop
    htop
    tmux
    bat
    tree
    nvd
    file
    lsof
    ncdu
    wget
    curl
    unzip
    zip
    p7zip
  ];
}

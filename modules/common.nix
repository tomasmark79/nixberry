# Shared policy for installed systems.
{
  config,
  lib,
  pkgs,
  ...
}:
{
  imports = [
    ./system/swap.nix
    ./system/networking/facts.nix
    ./services/ssh.nix # Key-only SSH is also used on installation and recovery media.
    ./services/backup
  ];

  time.timeZone = "Europe/Prague";
  i18n.defaultLocale = "cs_CZ.UTF-8";

  # Avoid a NixOS setup-etc.pl race where /etc/zoneinfo is briefly unlinked
  # while PID 1 recalculates OnCalendar timers with an explicit timezone.
  # /etc/static is swapped atomically, so /etc/static/zoneinfo stays readable
  # throughout switch-to-configuration.
  systemd.managerEnvironment.TZDIR = lib.mkIf (!config.system.etc.overlay.enable) (
    lib.mkForce "/etc/static/zoneinfo"
  );

  nix.settings.experimental-features = [
    "nix-command"
    "flakes"
  ];
  # Concurrency is sized for a server with 4 GB RAM.
  nix.settings.max-jobs = 1;
  nix.settings.cores = 4;

  # Keep Nix store and systemd journals bounded across all NixBerry machines.
  nix.gc = {
    automatic = lib.mkDefault true;
    dates = lib.mkDefault "weekly";
    options = lib.mkDefault "--delete-older-than 30d";
  };
  nix.optimise.automatic = lib.mkDefault true;
  services.journald.extraConfig = lib.mkDefault ''
    SystemMaxUse=500M
  '';

  networking.firewall.enable = true;

  environment.systemPackages = with pkgs; [
    git
    nvd
    tmux
  ];
}

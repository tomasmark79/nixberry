# Expanded ZRAM and disk swap tuning for a 4 GiB RAM desktop workstation.
{ config, lib, ... }:
{
  zramSwap = {
    enable = lib.mkForce true;
    algorithm = lib.mkForce "zstd";
    memoryPercent = lib.mkForce 100;
    memoryMax = lib.mkForce (4 * 1024 * 1024 * 1024);
    priority = lib.mkForce 100;
  };

  swapDevices = lib.mkForce [
    {
      device = if config.fileSystems."/".fsType == "btrfs" then "/swap/swapfile" else "/swapfile";
      size = 16 * 1024;
      priority = 10;
    }
  ];

  # Favor fast ZRAM compression before dropping hot page cache, and disable
  # multi-page swap read-ahead which hurts ZRAM latency.
  boot.kernel.sysctl = {
    "vm.swappiness" = 150;
    "vm.page-cluster" = 0;
    "vm.watermark_boost_factor" = 0;
    "vm.watermark_scale_factor" = 125;
  };

  # Reclaim memory cleanly under heavy desktop/build pressure instead of freezing.
  systemd.oomd = {
    enable = true;
    enableRootSlice = true;
    enableUserSlices = true;
    enableSystemSlice = true;
  };
}

# RPi5 platform settings; the server configuration selects services.
{ config, lib, ... }:
{
  imports = [
    ./options.nix
    ./system
  ];

  networking.hostName = config.nixberry.rpi.hostName;
  users.users.root.openssh.authorizedKeys.keyFiles =
    lib.optional (config.nixberry.rpi.adminKeyFile != null) config.nixberry.rpi.adminKeyFile;
  users.users.root.openssh.authorizedKeys.keys = config.nixberry.rpi.adminKeys;
  system.stateVersion = "26.05";
}

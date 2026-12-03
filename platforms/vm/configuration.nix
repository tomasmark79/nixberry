# x86_64 VM platform settings; the server configuration selects services.
{
  lib,
  nixberryAdmin ? {
    adminKeyFile = ../../admin.pub;
    adminKeys = [ ];
  },
  ...
}:
let
  keyFile = nixberryAdmin.adminKeyFile or null;
  keys = nixberryAdmin.adminKeys or [ ];
in
{
  imports = [
    ./system
  ];

  networking.hostName = "nixberry-vm";
  users.users.root.openssh.authorizedKeys.keyFiles = lib.optional (keyFile != null) keyFile;
  users.users.root.openssh.authorizedKeys.keys = keys;
  assertions = [
    {
      assertion = keyFile != null || keys != [ ];
      message = "NixBerry VM systems require adminKeyFile or non-empty adminKeys.";
    }
  ];
  system.stateVersion = "26.05";
}

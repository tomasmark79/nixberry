# Primary desktop user account for the workstation.
{ config, pkgs, ... }:
{
  users.users.tomas = {
    isNormalUser = true;
    description = "Tomas";
    initialPassword = "tomas";
    extraGroups = [
      "wheel"
      "video"
      "render"
      "audio"
      "input"
      "dialout"
    ];
    shell = pkgs.bashInteractive;
    openssh.authorizedKeys.keyFiles = [ config.nixberry.rpi.adminKeyFile ];
  };

  security.sudo.wheelNeedsPassword = false;
}

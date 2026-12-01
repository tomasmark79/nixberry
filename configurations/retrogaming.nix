# A gamepad-operated console; hardware and networking remain in the platform/target.
{ ... }:
{
  imports = [
    ../modules/common.nix
    ../modules/server-tools.nix
    ../modules/applications/retrogaming
  ];
}

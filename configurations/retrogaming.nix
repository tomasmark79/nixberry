# A gamepad-operated console; hardware and networking remain in the platform/target.
{ ... }:
{
  imports = [
    ./default.nix
    ../modules/common.nix
    ../modules/applications/retrogaming
  ];
}

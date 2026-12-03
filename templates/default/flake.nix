{
  description = "External NixBerry recipe";

  inputs = {
    nixberry.url = "github:tomasmark79/nixberry";
  };

  outputs =
    { nixberry, ... }:
    nixberry.lib.mkRecipe {
      # Replace with your own SSH public key, or pass adminKeyFile = ./admin.pub;
      adminKeys = [
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA replace-me"
      ];

      # Optional hypervisor host connections (only needed for online VM management).
      hosts = { };

      # Optional custom server configurations merged on top of NixBerry's built-in roles.
      configurations = {
        web-demo =
          { nixberryModules, pkgs, ... }:
          {
            imports = [ nixberryModules.common ];
            services.nginx.enable = true;
            networking.firewall.allowedTCPPorts = [ 80 ];
            environment.systemPackages = with pkgs; [ curl ];
          };
      };

      # Offline VM example (works without a hypervisor host declaration).
      vmTargets = {
        vm-demo-web = {
          backend = "libvirt";
          configuration = "web-demo";
          spec = {
            name = "vm-demo-web";
            memoryMiB = 2048;
            vcpus = 2;
            diskGiB = 16;
            mac = "52:54:00:aa:bb:01";
          };
        };
      };

      # Add Raspberry Pi 5 declarations here when needed.
      rpiTargets = { };
    };
}

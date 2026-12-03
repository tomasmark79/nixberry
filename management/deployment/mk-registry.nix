# Build a validated NixBerry deployment registry from hosts, VM instances and RPi targets.
{
  hosts ? { },
  vmInstances ? { },
  rpiTargets ? { },
  configurations,
}:
let
  rawHosts = hosts;
  assertHost =
    name: host:
    assert
      builtins.isAttrs host
      && builtins.elem (host.backend or "") [
        "libvirt"
        "hyperv"
        "proxmox"
        "virtualbox"
        "vmware"
      ]
      && builtins.isAttrs (host.connection or null)
      || throw "Host ${name}: declare a supported VM backend and a connection attribute set.";
    host;
  validatedHosts =
    assert
      builtins.isAttrs rawHosts || throw "hosts.nix must evaluate to an attribute set.";
    assert builtins.all (name: assertHost name rawHosts.${name} == rawHosts.${name}) (
      builtins.attrNames rawHosts
    );
    rawHosts;
  instances = builtins.mapAttrs (
    name: instance:
    let
      offline = !(instance ? host);
      host =
        if offline then
          assert
            builtins.elem (instance.backend or "") [
              "libvirt"
              "hyperv"
              "proxmox"
              "virtualbox"
              "vmware"
            ]
            || throw "Instance ${name}: offline preparation requires a supported VM backend.";
          {
            backend = instance.backend;
            connection.transport = "offline";
          }
        else
          validatedHosts.${instance.host}
            or (throw "Instance ${name}: host ${instance.host} is not declared.");
      expectedProfile =
        {
          libvirt = "nixberry-libvirt";
          hyperv = "nixberry-hyperv";
          proxmox = "nixberry-proxmox";
          virtualbox = "nixberry-virtualbox";
          vmware = "nixberry-vmware";
        }
        .${host.backend} or (throw "Instance ${name}: unsupported backend ${host.backend}.");
    in
    assert
      builtins.isBool (instance.allowReset or false)
      || throw "Instance ${name}: allowReset must be true or false in the VM declaration.";
    assert
      (instance.profile or expectedProfile) == expectedProfile
      || throw "Instance ${name}: the profile does not match backend ${host.backend}.";
    assert
      builtins.elem (instance.deploymentMethod or "image") [
        "iso"
        "image"
      ]
      || throw "Instance ${name}: deploymentMethod must be iso or image.";
    assert
      ((instance.security or { }).mode or "none") == "none"
      || (instance.deploymentMethod or "image") == "image"
      || throw "Instance ${name}: encrypted VMs require deploymentMethod = \"image\".";
    assert
      (instance.access or null) == null
      || offline
      || throw "Instance ${name}: access supports offline VMs without hypervisor management.";
    assert builtins.all (key: !(builtins.hasAttr key instance.spec)) (
      builtins.attrNames host.connection
    );
    instance
    // {
      inherit offline;
      allowReset = instance.allowReset or false;
      configuration = configurations.select instance;
      rootFilesystem = import ./root-filesystem.nix (instance.rootFilesystem or "ext4");
      deploymentMethod = instance.deploymentMethod or "image";
      security = import ./security.nix { security = instance.security or { }; };
      backup = import ./backup-policy.nix (instance.backup or { });
      capabilities = {
        build = true;
        export = true;
        system = !offline || (instance.access or null) != null;
        hypervisor = !offline;
      };
      host = instance.host or "offline:${name}";
      inherit (host) backend;
      profile = instance.profile or expectedProfile;
      guestHostName = instance.guestHostName or instance.spec.name;
      spec = import ./vm-network.nix {
        backend = host.backend;
        spec =
          (instance.deployment or { })
          // host.connection
          // instance.spec
          // (
            if host.backend == "libvirt" then
              {
                volume = instance.spec.volume or "${instance.spec.name}.qcow2";
                allowReset = instance.allowReset or false;
              }
            else
              { }
          );
      };
    }
  ) vmInstances;
  adapterMacs = builtins.concatLists (
    map (
      target:
      map (
        adapter:
        builtins.replaceStrings
          [
            ":"
            "-"
            "A"
            "B"
            "C"
            "D"
            "E"
            "F"
          ]
          [
            ""
            ""
            "a"
            "b"
            "c"
            "d"
            "e"
            "f"
          ]
          adapter.mac
      ) (target.spec.networkAdapters or (if target.spec ? mac then [ target.spec ] else [ ]))
    ) (builtins.attrValues instances)
  );
  normalizedRpiTargets = builtins.mapAttrs (
    name: target:
    {
      host = target.hostName;
      profile = name;
      backend = "rpi";
      configuration = configurations.select target;
      rootFilesystem = import ./root-filesystem.nix (target.rootFilesystem or "ext4");
      backup = import ./backup-policy.nix (target.backup or { });
      capabilities = {
        build = true;
        export = true;
        system = true;
        hypervisor = false;
      };
      spec = builtins.removeAttrs target [
        "adminKeyFile"
        "adminKeys"
        "configuration"
        "security"
        "backup"
      ];
    }
    // (
      let
        security = import ../rpi/security.nix { security = target.security or { }; };
      in
      if security.mode == "none" then { } else { inherit security; }
    )
  ) rpiTargets;
in
assert validatedHosts == validatedHosts;
assert builtins.intersectAttrs instances normalizedRpiTargets == { };
assert
  builtins.all (
    value: builtins.length (builtins.filter (other: other == value) adapterMacs) == 1
  ) adapterMacs
  || throw "VM adapter MAC addresses must be unique across the local inventory.";
{
  hosts = validatedHosts;
  inherit instances;
  # Unified inventory includes physical machines and VMs without duplicating RPi data.
  targets = instances // normalizedRpiTargets;
}

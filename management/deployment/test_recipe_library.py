import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_support import copy_test_recipe


TEST_KEY_1 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA ext-test-1"
TEST_KEY_2 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB ext-test-2"


def nix_eval(expr):
    result = subprocess.run(
        ["nix", "eval", "--impure", "--json", "--expr", expr],
        capture_output=True,
        text=True,
    )
    return result


class RecipeLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tempdir = tempfile.TemporaryDirectory(prefix="nixberry-lib-test-")
        cls.root = Path(cls.tempdir.name)
        cls.nixberry = cls.root / "nixberry"
        copy_test_recipe(Path(__file__).resolve().parents[2], cls.nixberry)
        cls.nixberry_uri = "path:" + str(cls.nixberry)

    @classmethod
    def tearDownClass(cls):
        cls.tempdir.cleanup()

    def test_metadata_and_exports(self):
        result = nix_eval(f'''
          let f = builtins.getFlake {json.dumps(self.nixberry_uri)}; in {{
            metadata = f.nixberryMetadata;
            hasMkRecipe = builtins.isFunction f.lib.mkRecipe;
            hasMkNixLintCheck = builtins.isFunction f.lib.mkNixLintCheck;
            formatterSystems = builtins.attrNames f.formatter;
            moduleNames = builtins.attrNames f.nixosModules;
            hasDefaultTemplate = builtins.hasAttr "default" f.templates;
            hasInternal = builtins.hasAttr "_internal" f;
          }}
        ''')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["hasMkRecipe"])
        self.assertTrue(data["hasMkNixLintCheck"])
        self.assertEqual(sorted(data["formatterSystems"]), ["aarch64-linux", "x86_64-linux"])
        self.assertTrue(data["hasDefaultTemplate"])
        self.assertFalse(data["hasInternal"])
        self.assertEqual(
            data["metadata"]["backends"],
            ["rpi", "libvirt", "hyperv", "proxmox", "virtualbox", "vmware"],
        )
        self.assertIn("default", data["metadata"]["configurations"])
        self.assertIn("router", data["metadata"]["configurations"])
        for mod in ("common", "server-tools", "emcx", "hstr", "router", "retrogaming"):
            self.assertIn(mod, data["moduleNames"])

    def test_external_inline_recipe_vm_rpi_luks_and_cli(self):
        ext = self.root / "ext-inline"
        ext.mkdir()
        (ext / "flake.nix").write_text(f'''{{
  inputs.nixberry.url = {json.dumps(self.nixberry_uri)};
  outputs = {{ nixberry, ... }}:
    nixberry.lib.mkRecipe {{
      adminKeys = [ {json.dumps(TEST_KEY_1)} ];
      configurations = {{
        web-ext = {{ nixberryModules, ... }}: {{
          imports = [ nixberryModules.common ];
          services.nginx.enable = true;
        }};
      }};
      vmTargets = {{
        vm-ext-web = {{
          backend = "libvirt";
          configuration = "web-ext";
          spec = {{
            name = "vm-ext-web";
            memoryMiB = 2048;
            vcpus = 2;
            diskGiB = 16;
            mac = "52:54:00:cc:dd:01";
          }};
        }};
        vm-ext-luks = {{
          backend = "proxmox";
          configuration = "default";
          security = {{ mode = "luks"; port = 2222; }};
          spec = {{
            name = "vm-ext-luks";
            memoryMiB = 2048;
            vcpus = 2;
            diskGiB = 16;
            mac = "52:54:00:cc:dd:02";
          }};
        }};
      }};
      rpiTargets = {{
        rpi-ext = {{
          hostName = "rpi-ext";
          hardwareSerial = "10000000deadbeef";
          installerAddress = "192.168.79.60";
          address = "192.168.79.60/24";
          gateway = "192.168.79.1";
          dns = [ "192.168.79.1" ];
          lanMac = "2c:cf:67:aa:bb:01";
          diskDevice = "/dev/disk/by-id/usb-TEST-EXT";
          diskSerial = "SSD-EXT-01";
          rootGiB = 32;
          configuration = "default";
          security = {{ mode = "luks"; port = 2222; }};
        }};
      }};
    }};
}}
''')
        ext_uri = "path:" + str(ext)
        result = nix_eval(f'''
          let f = builtins.getFlake {json.dumps(ext_uri)}; in {{
            hasInternal = builtins.hasAttr "_internal" f;
            targets = builtins.attrNames f.nixberryDeployment.targets;
            configs = f.nixberryConfigurations;
            vmWeb = {{
              hostName = f.nixberrySystems.vm-ext-web.config.networking.hostName;
              nginx = f.nixberrySystems.vm-ext-web.config.services.nginx.enable;
              keys = f.nixberrySystems.vm-ext-web.config.users.users.root.openssh.authorizedKeys.keys;
              keyFiles = f.nixberrySystems.vm-ext-web.config.users.users.root.openssh.authorizedKeys.keyFiles;
              drv = f.nixberrySystems.vm-ext-web.config.system.build.toplevel.drvPath;
              isoDrv = f.nixberryInstallers.vm-ext-web.drvPath;
            }};
            vmLuks = {{
              earlyKeys = f.nixberrySystems.vm-ext-luks.config.boot.initrd.network.ssh.authorizedKeys;
              drv = f.nixberrySystems.vm-ext-luks.config.system.build.toplevel.drvPath;
            }};
            rpiLuks = {{
              keys = f.nixberrySystems.rpi-ext.config.users.users.root.openssh.authorizedKeys.keys;
              keyFiles = f.nixberrySystems.rpi-ext.config.users.users.root.openssh.authorizedKeys.keyFiles;
              earlyKeys = f.nixberrySystems.rpi-ext.config.boot.initrd.network.ssh.authorizedKeys;
              recoveryKeys = f.nixberryRpiRecoveries.rpi-ext.config.users.users.root.openssh.authorizedKeys.keys;
              drv = f.nixberrySystems.rpi-ext.config.system.build.toplevel.drvPath;
              sdDrv = f.packages.x86_64-linux.nixberry-rpi-installer.drvPath;
            }};
          }}
        ''')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertFalse(data["hasInternal"])
        self.assertEqual(sorted(data["targets"]), ["rpi-ext", "vm-ext-luks", "vm-ext-web"])
        self.assertIn("web-ext", data["configs"])
        self.assertIn("router", data["configs"])

        self.assertEqual(data["vmWeb"]["hostName"], "vm-ext-web")
        self.assertTrue(data["vmWeb"]["nginx"])
        self.assertEqual(data["vmWeb"]["keys"], [TEST_KEY_1])
        self.assertEqual(data["vmWeb"]["keyFiles"], [])
        self.assertTrue(data["vmWeb"]["drv"].endswith(".drv"))
        self.assertTrue(data["vmWeb"]["isoDrv"].endswith(".drv"))

        self.assertEqual(
            data["vmLuks"]["earlyKeys"],
            [f'restrict,pty,command="systemctl default" {TEST_KEY_1}'],
        )
        self.assertTrue(data["vmLuks"]["drv"].endswith(".drv"))

        self.assertEqual(data["rpiLuks"]["keys"], [TEST_KEY_1])
        self.assertEqual(data["rpiLuks"]["keyFiles"], [])
        self.assertEqual(
            data["rpiLuks"]["earlyKeys"],
            [f'restrict,pty,command="systemctl default" {TEST_KEY_1}'],
        )
        self.assertEqual(data["rpiLuks"]["recoveryKeys"], [TEST_KEY_1])
        self.assertTrue(data["rpiLuks"]["drv"].endswith(".drv"))
        self.assertTrue(data["rpiLuks"]["sdDrv"].endswith(".drv"))

        # Verify the external recipe's own nixberry CLI package lists its targets.
        cli = subprocess.run(
            ["nix", "run", "--no-write-lock-file", f"{ext_uri}#nixberry", "--", "list", "--json"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(cli.returncode, 0, cli.stderr)
        listed = json.loads(cli.stdout)
        names = sorted(listed.keys())
        self.assertEqual(names, ["rpi-ext", "vm-ext-luks", "vm-ext-web"])

    def test_external_directory_recipe_with_admin_key_file(self):
        ext = self.root / "ext-dir"
        (ext / "configurations").mkdir(parents=True)
        (ext / "admin.pub").write_text(TEST_KEY_2 + "\n")
        (ext / "configurations" / "custom-dir.nix").write_text('''{ nixberryModules, ... }: {
  imports = [ nixberryModules.common ];
  networking.firewall.allowedTCPPorts = [ 8080 ];
}
''')
        (ext / "flake.nix").write_text(f'''{{
  inputs.nixberry.url = {json.dumps(self.nixberry_uri)};
  outputs = {{ nixberry, ... }}:
    nixberry.lib.mkRecipe {{
      adminKeyFile = ./admin.pub;
      configurations = ./configurations;
      vmTargets = {{
        vm-dir-demo = {{
          backend = "virtualbox";
          configuration = "custom-dir";
          spec = {{
            name = "vm-dir-demo";
            memoryMiB = 2048;
            vcpus = 2;
            diskGiB = 16;
            mac = "52:54:00:cc:dd:10";
          }};
        }};
      }};
    }};
}}
''')
        ext_uri = "path:" + str(ext)
        result = nix_eval(f'''
          let f = builtins.getFlake {json.dumps(ext_uri)}; in {{
            configs = f.nixberryConfigurations;
            ports = f.nixberrySystems.vm-dir-demo.config.networking.firewall.allowedTCPPorts;
            keyFilesCount = builtins.length f.nixberrySystems.vm-dir-demo.config.users.users.root.openssh.authorizedKeys.keyFiles;
            drv = f.nixberrySystems.vm-dir-demo.config.system.build.toplevel.drvPath;
          }}
        ''')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertIn("custom-dir", data["configs"])
        self.assertIn("default", data["configs"])
        self.assertIn(8080, data["ports"])
        self.assertEqual(data["keyFilesCount"], 1)
        self.assertTrue(data["drv"].endswith(".drv"))

    def test_default_template_evaluates(self):
        tpl = self.root / "from-template"
        shutil.copytree(self.nixberry / "templates" / "default", tpl)
        flake_text = (tpl / "flake.nix").read_text().replace(
            '"github:tomasmark79/nixberry"',
            json.dumps(self.nixberry_uri),
        )
        (tpl / "flake.nix").write_text(flake_text)
        tpl_uri = "path:" + str(tpl)
        result = nix_eval(f'''
          let f = builtins.getFlake {json.dumps(tpl_uri)}; in {{
            targets = builtins.attrNames f.nixberryDeployment.targets;
            drv = f.nixberrySystems.vm-demo-web.config.system.build.toplevel.drvPath;
          }}
        ''')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["targets"], ["vm-demo-web"])
        self.assertTrue(data["drv"].endswith(".drv"))

    def test_invalid_configuration_name_rejected(self):
        ext = self.root / "ext-invalid"
        ext.mkdir()
        (ext / "flake.nix").write_text(f'''{{
  inputs.nixberry.url = {json.dumps(self.nixberry_uri)};
  outputs = {{ nixberry, ... }}:
    nixberry.lib.mkRecipe {{
      adminKeys = [ {json.dumps(TEST_KEY_1)} ];
      configurations = {{
        Bad_Name = {{ ... }}: {{ }};
      }};
    }};
}}
''')
        result = nix_eval(f'(builtins.getFlake {json.dumps("path:" + str(ext))}).nixberryConfigurations')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid configuration name", result.stderr)

    def test_missing_admin_keys_fails_assertion(self):
        ext = self.root / "ext-no-keys"
        ext.mkdir()
        (ext / "flake.nix").write_text(f'''{{
  inputs.nixberry.url = {json.dumps(self.nixberry_uri)};
  outputs = {{ nixberry, ... }}:
    nixberry.lib.mkRecipe {{
      vmTargets = {{
        vm-nokey = {{
          backend = "libvirt";
          spec = {{
            name = "vm-nokey";
            memoryMiB = 2048;
            vcpus = 2;
            diskGiB = 16;
            mac = "52:54:00:cc:dd:99";
          }};
        }};
      }};
    }};
}}
''')
        result = nix_eval(
            f'(builtins.getFlake {json.dumps("path:" + str(ext))}).nixberrySystems.vm-nokey.config.system.build.toplevel.drvPath'
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("require adminKeyFile or non-empty adminKeys", result.stderr)

    def test_external_recipe_normalizes_named_rpi_network(self):
        ext = self.root / "ext-named-rpi"
        ext.mkdir()
        (ext / "flake.nix").write_text(f'''{{
  inputs.nixberry.url = {json.dumps(self.nixberry_uri)};
  outputs = {{ nixberry, ... }}:
    nixberry.lib.mkRecipe {{
      adminKeys = [ {json.dumps(TEST_KEY_1)} ];
      rpiTargets = {{
        rpi-multi = {{
          hostName = "rpi-multi";
          hardwareSerial = "20000000deadbeef";
          installerAddress = "192.168.79.61";
          diskDevice = "/dev/disk/by-id/usb-TEST-MULTI";
          diskSerial = "SSD-MULTI-01";
          rootGiB = 32;
          network = {{
            primary = "lan0";
            recoveryInterface = "lan0";
            dns = [ "1.1.1.1" ];
            interfaces = {{
              lan0 = {{ mac = "2c:cf:67:aa:bb:10"; address = "192.168.79.1/24"; }};
              wan0 = {{ mac = "60:7d:09:11:e9:10"; address = "10.40.50.25/24"; gateway = "10.40.50.1"; }};
            }};
          }};
        }};
      }};
    }};
}}
''')
        result = nix_eval(f'''
          let f = builtins.getFlake {json.dumps("path:" + str(ext))}; in {{
            address = f.nixberryDeployment.targets.rpi-multi.spec.address;
            lanMac = f.nixberryDeployment.targets.rpi-multi.spec.lanMac;
            drv = f.nixberrySystems.rpi-multi.config.system.build.toplevel.drvPath;
          }}
        ''')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["address"], "192.168.79.1/24")
        self.assertEqual(data["lanMac"], "2c:cf:67:aa:bb:10")
        self.assertTrue(data["drv"].endswith(".drv"))


if __name__ == "__main__":
    unittest.main()

// Pure NixBerry recipe generator: validates state and emits flake.nix, README.md, .gitignore, and CI workflow.
import { BACKEND_META, SERVICE_BLOCKS } from "./presets.js";

const NAME_RE = /^[a-z][a-z0-9-]{0,38}[a-z0-9]$|^[a-z]$/;
const RESERVED_NAMES = new Set([
  "con", "prn", "aux", "nul",
  "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
  "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
]);
const MAC_RE = /^([0-9a-f]{2}:){5}[0-9a-f]{2}$/;
const SERIAL_RE = /^[0-9a-f]{16}$/;
const IPV4_RE = /^(\d{1,3}\.){3}\d{1,3}$/;
const IPV4_CIDR_RE = /^(\d{1,3}\.){3}\d{1,3}\/(\d|[12]\d|3[0-2])$/;

export function nixStr(value) {
  return JSON.stringify(String(value)).replace(/\$\{/g, "\\${");
}

function parseList(raw) {
  return String(raw || "")
    .split(/[\s,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function parsePorts(raw) {
  return parseList(raw)
    .map((s) => Number.parseInt(s, 10))
    .filter((n) => Number.isInteger(n) && n >= 1 && n <= 65535);
}

function parseAdminKeys(raw) {
  return String(raw || "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#"));
}

function needsCustomConfig(target) {
  const services = target.services || [];
  const packages = target.packages || [];
  const extraPorts = parsePorts(target.extraPorts);
  return services.length > 0 || packages.length > 0 || extraPorts.length > 0;
}

function customConfigName(target) {
  return `custom-${target.name}`;
}

export function validateRecipe(state) {
  const errors = [];
  const keys = parseAdminKeys(state.adminKeysText);
  if (keys.length === 0) {
    errors.push("Add at least one SSH public key (e.g. ssh-ed25519 ...) so you can log in to your targets.");
  }

  const targets = state.targets || [];
  if (targets.length === 0) {
    errors.push("Add at least one target machine (VM or Raspberry Pi 5).");
  }

  const seenNames = new Set();
  const seenMacs = new Set();

  for (const t of targets) {
    const label = t.name || "(unnamed)";
    if (!NAME_RE.test(t.name || "") || RESERVED_NAMES.has(t.name)) {
      errors.push(`Target "${label}": name must be 1–40 lowercase letters, digits or hyphens (starting with a letter, not ending with a hyphen).`);
    }
    if (seenNames.has(t.name)) {
      errors.push(`Duplicate target name "${label}". Each target must have a unique name.`);
    }
    seenNames.add(t.name);

    if (!BACKEND_META[t.backend]) {
      errors.push(`Target "${label}": unsupported backend "${t.backend}".`);
      continue;
    }

    if (t.luks) {
      const port = Number(t.luksPort);
      if (!Number.isInteger(port) || port < 1 || port > 65535 || port === 22) {
        errors.push(`Target "${label}": LUKS early-boot SSH port must be 1–65535 and different from port 22.`);
      }
    }

    if (t.backend === "rpi") {
      if ((t.name || "").length > 11) {
        errors.push(`RPi target "${label}": keep host name ≤ 11 characters so the default "<name>-root" partition label fits ext4's 16-character limit.`);
      }
      if (!SERIAL_RE.test((t.hardwareSerial || "").toLowerCase())) {
        errors.push(`RPi target "${label}": hardwareSerial must be 16 lowercase hex characters (from /proc/device-tree/serial-number).`);
      }
      if (!IPV4_RE.test(t.installerAddress || "") || t.installerAddress === "192.168.79.1") {
        errors.push(`RPi target "${label}": installerAddress must be a valid IPv4 address (and not 192.168.79.1).`);
      }
      if (!IPV4_CIDR_RE.test(t.address || "")) {
        errors.push(`RPi target "${label}": address must be IPv4 with prefix (e.g. 192.168.1.60/24).`);
      }
      if (!IPV4_RE.test(t.gateway || "")) {
        errors.push(`RPi target "${label}": gateway must be a valid IPv4 address.`);
      }
      if (parseList(t.dns).length === 0) {
        errors.push(`RPi target "${label}": provide at least one DNS server IP.`);
      }
      if (!MAC_RE.test((t.lanMac || "").toLowerCase())) {
        errors.push(`RPi target "${label}": lanMac must be a valid MAC address (aa:bb:cc:dd:ee:ff).`);
      }
      if (!String(t.diskDevice || "").startsWith("/dev/disk/by-id/")) {
        errors.push(`RPi target "${label}": diskDevice must start with /dev/disk/by-id/.`);
      }
      if (!String(t.diskSerial || "").trim()) {
        errors.push(`RPi target "${label}": diskSerial is required.`);
      }
    } else {
      const mac = (t.mac || "").toLowerCase();
      if (!MAC_RE.test(mac)) {
        errors.push(`VM target "${label}": MAC address must be in aa:bb:cc:dd:ee:ff format.`);
      } else if (seenMacs.has(mac)) {
        errors.push(`Duplicate VM MAC address "${mac}". Each VM must have a unique MAC.`);
      } else {
        seenMacs.add(mac);
      }
      if (t.networkMode === "static") {
        if (!IPV4_CIDR_RE.test(t.address || "")) {
          errors.push(`VM target "${label}": static address must be IPv4/prefix (e.g. 192.168.1.50/24).`);
        }
        if (!IPV4_RE.test(t.gateway || "")) {
          errors.push(`VM target "${label}": static gateway must be a valid IPv4 address.`);
        }
        if (parseList(t.dns).length === 0) {
          errors.push(`VM target "${label}": static networking requires at least one DNS server.`);
        }
      }
    }
  }

  return errors;
}

function renderCustomConfigModule(target) {
  const serviceMap = new Map(SERVICE_BLOCKS.map((s) => [s.id, s]));
  const selectedServices = (target.services || [])
    .map((id) => serviceMap.get(id))
    .filter(Boolean);

  const imports = ["nixberryModules.common"];
  if (target.role === "retrogaming") {
    imports.push("nixberry.nixosModules.retrogaming");
  } else if (target.role === "router") {
    imports.push("nixberry.nixosModules.router");
  } else {
    imports.push("nixberry.nixosModules.server-tools");
  }

  const tcpPorts = new Set(parsePorts(target.extraPorts));
  const udpPorts = new Set();
  const serviceLines = [];
  for (const svc of selectedServices) {
    for (const p of svc.ports || []) tcpPorts.add(p);
    for (const p of svc.udpPorts || []) udpPorts.add(p);
    for (const line of svc.nix) serviceLines.push(line);
  }

  const pkgs = [...new Set(target.packages || [])];
  const needsPkgsArg = pkgs.length > 0;
  const args = needsPkgsArg ? "{ nixberryModules, pkgs, ... }:" : "{ nixberryModules, ... }:";

  const lines = [];
  lines.push(`        ${customConfigName(target)} =`);
  lines.push(`          ${args}`);
  lines.push(`          {`);
  lines.push(`            imports = [`);
  for (const imp of imports) {
    lines.push(`              ${imp}`);
  }
  lines.push(`            ];`);
  for (const sl of serviceLines) {
    lines.push(`            ${sl}`);
  }
  if (tcpPorts.size > 0) {
    const sorted = [...tcpPorts].sort((a, b) => a - b);
    lines.push(`            networking.firewall.allowedTCPPorts = [ ${sorted.join(" ")} ];`);
  }
  if (udpPorts.size > 0) {
    const sorted = [...udpPorts].sort((a, b) => a - b);
    lines.push(`            networking.firewall.allowedUDPPorts = [ ${sorted.join(" ")} ];`);
  }
  if (pkgs.length > 0) {
    lines.push(`            environment.systemPackages = with pkgs; [`);
    for (const p of pkgs) {
      lines.push(`              ${p}`);
    }
    lines.push(`            ];`);
  }
  lines.push(`          };`);
  return lines.join("\n");
}

function renderVmTarget(target) {
  const configName = needsCustomConfig(target) ? customConfigName(target) : (target.role || "default");
  const method = target.luks ? "image" : (target.deploymentMethod || "image");
  const lines = [];
  lines.push(`        ${target.name} = {`);
  lines.push(`          backend = ${nixStr(target.backend)};`);
  lines.push(`          configuration = ${nixStr(configName)};`);
  lines.push(`          rootFilesystem = ${nixStr(target.rootFilesystem || "ext4")};`);
  lines.push(`          deploymentMethod = ${nixStr(method)};`);
  if (target.luks) {
    lines.push(`          security = {`);
    lines.push(`            mode = "luks";`);
    lines.push(`            port = ${Number(target.luksPort) || 2222};`);
    lines.push(`          };`);
  }
  if (target.networkMode === "static") {
    const dns = parseList(target.dns).map(nixStr).join(" ");
    lines.push(`          network = {`);
    lines.push(`            mode = "static";`);
    lines.push(`            address = ${nixStr(target.address)};`);
    lines.push(`            gateway = ${nixStr(target.gateway)};`);
    lines.push(`            dns = [ ${dns} ];`);
    lines.push(`          };`);
  }
  lines.push(`          spec = {`);
  lines.push(`            name = ${nixStr(target.name)};`);
  lines.push(`            memoryMiB = ${Number(target.memoryMiB) || 2048};`);
  lines.push(`            vcpus = ${Number(target.vcpus) || 2};`);
  lines.push(`            diskGiB = ${Number(target.diskGiB) || 32};`);
  lines.push(`            mac = ${nixStr((target.mac || "").toLowerCase())};`);
  lines.push(`          };`);
  lines.push(`        };`);
  return lines.join("\n");
}

function renderRpiTarget(target) {
  const configName = needsCustomConfig(target) ? customConfigName(target) : (target.role || "default");
  const dns = parseList(target.dns).map(nixStr).join(" ");
  const lines = [];
  lines.push(`        ${target.name} = {`);
  lines.push(`          hostName = ${nixStr(target.name)};`);
  lines.push(`          configuration = ${nixStr(configName)};`);
  lines.push(`          rootFilesystem = ${nixStr(target.rootFilesystem || "ext4")};`);
  lines.push(`          hardwareSerial = ${nixStr((target.hardwareSerial || "").toLowerCase())};`);
  lines.push(`          installerAddress = ${nixStr(target.installerAddress)};`);
  lines.push(`          address = ${nixStr(target.address)};`);
  lines.push(`          gateway = ${nixStr(target.gateway)};`);
  lines.push(`          dns = [ ${dns} ];`);
  lines.push(`          lanMac = ${nixStr((target.lanMac || "").toLowerCase())};`);
  lines.push(`          diskDevice = ${nixStr(target.diskDevice)};`);
  lines.push(`          diskSerial = ${nixStr(target.diskSerial)};`);
  lines.push(`          rootGiB = ${Number(target.rootGiB) || 64};`);
  if (target.luks) {
    lines.push(`          security = {`);
    lines.push(`            mode = "luks";`);
    lines.push(`            port = ${Number(target.luksPort) || 2222};`);
    lines.push(`          };`);
  }
  lines.push(`        };`);
  return lines.join("\n");
}

export function generateFlakeNix(state) {
  const description = (state.projectName || "My NixBerry recipe").trim();
  const nixberryUrl = (state.nixberryUrl || "github:tomasmark79/nixberry").trim();
  const keys = parseAdminKeys(state.adminKeysText);
  const targets = state.targets || [];
  const vmTargets = targets.filter((t) => t.backend !== "rpi");
  const rpiTargets = targets.filter((t) => t.backend === "rpi");
  const customTargets = targets.filter(needsCustomConfig);

  const lines = [];
  lines.push(`{`);
  lines.push(`  description = ${nixStr(description)};`);
  lines.push(``);
  lines.push(`  inputs = {`);
  lines.push(`    nixberry.url = ${nixStr(nixberryUrl)};`);
  lines.push(`  };`);
  lines.push(``);
  lines.push(`  outputs =`);
  lines.push(`    { nixberry, ... }:`);
  lines.push(`    nixberry.lib.mkRecipe {`);
  lines.push(`      adminKeys = [`);
  for (const k of keys) {
    lines.push(`        ${nixStr(k)}`);
  }
  lines.push(`      ];`);
  lines.push(``);
  lines.push(`      hosts = { };`);
  lines.push(``);

  if (customTargets.length > 0) {
    lines.push(`      configurations = {`);
    for (const t of customTargets) {
      lines.push(renderCustomConfigModule(t));
    }
    lines.push(`      };`);
  } else {
    lines.push(`      configurations = { };`);
  }
  lines.push(``);

  if (vmTargets.length > 0) {
    lines.push(`      vmTargets = {`);
    for (const t of vmTargets) {
      lines.push(renderVmTarget(t));
    }
    lines.push(`      };`);
  } else {
    lines.push(`      vmTargets = { };`);
  }
  lines.push(``);

  if (rpiTargets.length > 0) {
    lines.push(`      rpiTargets = {`);
    for (const t of rpiTargets) {
      lines.push(renderRpiTarget(t));
    }
    lines.push(`      };`);
  } else {
    lines.push(`      rpiTargets = { };`);
  }

  lines.push(`    };`);
  lines.push(`}`);
  return lines.join("\n") + "\n";
}

export function generateGitHubWorkflow(state) {
  const targets = state.targets || [];
  const vmPlain = targets.filter((t) => t.backend !== "rpi" && !t.luks);
  const vmLuks = targets.filter((t) => t.backend !== "rpi" && t.luks);
  const rpiTargets = targets.filter((t) => t.backend === "rpi");

  const lines = [];
  lines.push(`name: Build NixBerry Images`);
  lines.push(``);
  lines.push(`on:`);
  lines.push(`  workflow_dispatch:`);
  lines.push(`  push:`);
  lines.push(`    branches: [ main ]`);
  lines.push(``);
  lines.push(`jobs:`);

  if (vmPlain.length > 0 || (vmLuks.length === 0 && rpiTargets.length === 0)) {
    lines.push(`  build-vm-images:`);
    lines.push(`    runs-on: ubuntu-latest`);
    lines.push(`    steps:`);
    lines.push(`      - uses: actions/checkout@v4`);
    lines.push(`      - uses: DeterminateSystems/nix-installer-action@main`);
    lines.push(`      - uses: DeterminateSystems/magic-nix-cache-action@main`);
    for (const t of vmPlain) {
      const attr = t.deploymentMethod === "iso"
        ? `nixberryInstallers.${t.name}`
        : `nixberryImages.${t.name}`;
      lines.push(`      - name: Build ${t.name} (${t.backend})`);
      lines.push(`        run: |`);
      lines.push(`          nix build --out-link out-${t.name} .#${attr}`);
      lines.push(`          mkdir -p artifacts/${t.name}`);
      lines.push(`          cp -rL out-${t.name}/. artifacts/${t.name}/`);
      lines.push(`      - name: Upload ${t.name} artifact`);
      lines.push(`        uses: actions/upload-artifact@v4`);
      lines.push(`        with:`);
      lines.push(`          name: ${t.name}-${t.backend}`);
      lines.push(`          path: artifacts/${t.name}/`);
    }
    if (vmPlain.length === 0) {
      lines.push(`      - name: Evaluate flake outputs`);
      lines.push(`        run: nix eval --json .#nixberryDeployment.targets`);
    }
  }

  if (vmLuks.length > 0) {
    lines.push(`  evaluate-encrypted-vms:`);
    lines.push(`    runs-on: ubuntu-latest`);
    lines.push(`    steps:`);
    lines.push(`      - uses: actions/checkout@v4`);
    lines.push(`      - uses: DeterminateSystems/nix-installer-action@main`);
    lines.push(`      - uses: DeterminateSystems/magic-nix-cache-action@main`);
    for (const t of vmLuks) {
      lines.push(`      - name: Build system closure for encrypted VM ${t.name}`);
      lines.push(`        # Encrypted disk images are prepared locally with a runtime passphrase (never stored in CI).`);
      lines.push(`        run: nix build --no-link .#nixberrySystems.${t.name}.config.system.build.toplevel`);
    }
  }

  if (rpiTargets.length > 0) {
    lines.push(`  build-rpi-recovery-sd:`);
    lines.push(`    runs-on: ubuntu-24.04-arm`);
    lines.push(`    steps:`);
    lines.push(`      - uses: actions/checkout@v4`);
    lines.push(`      - uses: DeterminateSystems/nix-installer-action@main`);
    lines.push(`      - uses: DeterminateSystems/magic-nix-cache-action@main`);
    lines.push(`      - name: Build Raspberry Pi 5 recovery SD image`);
    lines.push(`        run: |`);
    lines.push(`          nix build --out-link out-rpi-sd .#nixosConfigurations.nixberry-rpi-installer.config.system.build.sdImage`);
    lines.push(`          mkdir -p artifacts/rpi-sd`);
    lines.push(`          cp -rL out-rpi-sd/. artifacts/rpi-sd/`);
    lines.push(`      - name: Upload RPi 5 SD image`);
    lines.push(`        uses: actions/upload-artifact@v4`);
    lines.push(`        with:`);
    lines.push(`          name: nixberry-rpi5-recovery-sd`);
    lines.push(`          path: artifacts/rpi-sd/`);
  }

  return lines.join("\n") + "\n";
}

export function projectSlug(state) {
  return (
    (state.projectName || "nixberry-recipe")
      .toLowerCase()
      .replace(/[^a-z0-9-]+/g, "-")
      .replace(/^-|-$/g, "") || "nixberry-recipe"
  );
}

export function platformArtifactGuide(target) {
  if (target.backend === "rpi") {
    const steps = [
      "Extract the downloaded GitHub artifact ZIP (and decompress `.img.zst` with `zstd -d` if compressed).",
      "Flash the `.img` file to a microSD card using Raspberry Pi Imager (Use custom) or `dd`.",
      `Boot the Raspberry Pi 5 from the SD card and connect via SSH: \`ssh root@${target.installerAddress || "<rpi-ip>"}\`.`,
      "Follow NixBerry's RPi 5 recovery/install workflow to partition and install onto the target SSD.",
    ];
    if (target.luks) {
      steps.push(
        `After installation, unlock the LUKS-encrypted root on boot via early-boot SSH: \`ssh -p ${target.luksPort || 2222} root@${(target.address || "").split("/")[0] || "<rpi-ip>"}\`.`
      );
    }
    return {
      artifact: "nixberry-rpi5-recovery-sd (contains .img / .img.zst)",
      steps,
    };
  }
  if (target.luks) {
    return {
      artifact: `Encrypted VM — built locally with your LUKS passphrase`,
      steps: [
        `GitHub Actions verifies the system closure, while the encrypted disk image is prepared locally so your LUKS passphrase never leaves your machine.`,
        `Run \`NIXBERRY_RECIPE="$PWD" nix run .#nixberry -- prepare-image ${target.name} --output ./out-${target.name}\` on a Linux machine with Nix.`,
        `On every boot, unlock the encrypted root over early-boot SSH: \`ssh -p ${target.luksPort || 2222} root@<vm-ip>\`.`,
      ],
    };
  }
  if (target.deploymentMethod === "iso") {
    return {
      artifact: `${target.name}-${target.backend} (contains iso/*.iso)`,
      steps: [
        "Extract the downloaded GitHub artifact ZIP to get the `.iso` installer image.",
        `Attach the \`.iso\` to a new ${BACKEND_META[target.backend].label} VM with an empty ${target.diskGiB || 32} GiB virtual disk and boot from it.`,
        "Connect over SSH (`ssh root@<vm-ip>`) or the VM console and run `nixberry-install` to install onto disk, then detach the ISO and reboot.",
      ],
    };
  }
  const byBackend = {
    proxmox: {
      artifact: `${target.name}-proxmox (contains system.qcow2)`,
      steps: [
        "Extract the downloaded GitHub artifact ZIP to get `system.qcow2`.",
        "Copy `system.qcow2` to your Proxmox node and import it into a new VM: `qm importdisk <VMID> system.qcow2 local-lvm`.",
        "Attach the imported disk as SCSI/VirtIO, set it as boot device, and start the VM.",
      ],
    },
    libvirt: {
      artifact: `${target.name}-libvirt (contains system.qcow2)`,
      steps: [
        "Extract the downloaded GitHub artifact ZIP to get `system.qcow2`.",
        "Create a new VM in `virt-manager` (Import existing disk image) or run `virt-install --import --disk path=system.qcow2,format=qcow2 ...`.",
        "Start the VM and connect via SSH (`ssh root@<vm-ip>`).",
      ],
    },
    virtualbox: {
      artifact: `${target.name}-virtualbox (contains system.vdi)`,
      steps: [
        "Extract the downloaded GitHub artifact ZIP to get `system.vdi`.",
        "In VirtualBox, create a new Linux (64-bit) VM and select *Use an Existing Virtual Hard Disk File* → `system.vdi`.",
        "Start the VM (Bridged or Host-Only adapter recommended for SSH access).",
      ],
    },
    vmware: {
      artifact: `${target.name}-vmware (contains system.vmdk)`,
      steps: [
        "Extract the downloaded GitHub artifact ZIP to get `system.vmdk`.",
        "In VMware Workstation, create a Custom VM and choose *Use an existing virtual disk* → `system.vmdk`.",
        "Power on the VM and connect via SSH (`ssh root@<vm-ip>`).",
      ],
    },
    hyperv: {
      artifact: `${target.name}-hyperv (contains system.vhdx)`,
      steps: [
        "Extract the downloaded GitHub artifact ZIP to get `system.vhdx`.",
        "In Hyper-V Manager, create a Generation 2 VM, disable Secure Boot in Firmware settings, and attach `system.vhdx`.",
        "Start the VM and connect via SSH (`ssh root@<vm-ip>`).",
      ],
    },
  };
  return byBackend[target.backend] || {
    artifact: `${target.name}-${target.backend}`,
    steps: ["Extract the downloaded GitHub artifact ZIP and attach the disk image to your hypervisor."],
  };
}

export function generateReadme(state) {
  const name = (state.projectName || "My NixBerry Recipe").trim();
  const slug = projectSlug(state);
  const targets = state.targets || [];
  const lines = [];
  lines.push(`# ${name}`);
  lines.push(``);
  lines.push(`Generated with **NixBerry Studio** — powered by [NixBerry](https://github.com/tomasmark79/nixberry) (\`nixberry.lib.mkRecipe\`).`);
  lines.push(``);
  lines.push(`## Declared targets`);
  lines.push(``);
  lines.push(`| Target | Platform | Role | Filesystem | Encryption |`);
  lines.push(`| --- | --- | --- | --- | --- |`);
  for (const t of targets) {
    const meta = BACKEND_META[t.backend];
    const role = needsCustomConfig(t) ? `${t.role} + custom` : t.role;
    const enc = t.luks ? `LUKS (unlock port ${t.luksPort || 2222})` : "none";
    lines.push(`| \`${t.name}\` | ${meta ? meta.label : t.backend} | \`${role}\` | \`${t.rootFilesystem || "ext4"}\` | ${enc} |`);
  }

  if (state.includeCiWorkflow) {
    lines.push(``);
    lines.push(`## A–Z Guide: Build & download your image with GitHub Actions (no local Nix needed)`);
    lines.push(``);
    lines.push(`### 1. Extract the downloaded ZIP (keep hidden files!)`);
    lines.push(``);
    lines.push("```sh");
    lines.push(`unzip ${slug}.zip -d ${slug}`);
    lines.push(`cd ${slug}`);
    lines.push("```");
    lines.push(``);
    lines.push(`> Make sure the hidden \`.github/workflows/build.yml\` file is present (run \`ls -la .github/workflows\`).`);
    lines.push(``);
    lines.push(`### 2. Push to a new GitHub repository`);
    lines.push(``);
    lines.push(`Create an empty repository on GitHub (Private or Public, without initializing a README), then push:`);
    lines.push(``);
    lines.push("```sh");
    lines.push(`git init -b main`);
    lines.push(`git add -A`);
    lines.push(`git commit -m "Initial NixBerry recipe"`);
    lines.push(`git remote add origin https://github.com/<YOUR-USER>/${slug}.git`);
    lines.push(`git push -u origin main`);
    lines.push("```");
    lines.push(``);
    lines.push(`### 3. Wait for the build and download the artifact`);
    lines.push(``);
    lines.push(`1. Open your GitHub repository → **Actions** tab → **Build NixBerry Images**.`);
    lines.push(`2. Wait for the workflow run to finish (typically 4–6 minutes on the first build).`);
    lines.push(`3. Click the completed run, scroll down to **Artifacts**, and download your image archive.`);
    lines.push(``);
    lines.push(`### 4. Boot your target & connect over SSH`);
    lines.push(``);
    for (const t of targets) {
      const guide = platformArtifactGuide(t);
      lines.push(`#### \`${t.name}\` (${BACKEND_META[t.backend]?.label || t.backend})`);
      lines.push(`- **Artifact:** \`${guide.artifact}\``);
      for (const step of guide.steps) {
        lines.push(`- ${step}`);
      }
      lines.push(``);
    }
    lines.push(`Log in using the SSH private key matching your configured \`adminKeys\`:`);
    lines.push(``);
    lines.push("```sh");
    lines.push(`ssh root@<target-ip>`);
    lines.push("```");
  }

  lines.push(``);
  lines.push(`## Option B: Local build on NixOS / Linux with Nix`);
  lines.push(``);
  lines.push(`No \`git init\` is required when using \`path:.#...\` inside the extracted folder:`);
  lines.push(``);
  lines.push("```sh");
  lines.push(`unzip ${slug}.zip -d ${slug}`);
  lines.push(`cd ${slug}`);
  lines.push(``);
  lines.push(`# Inspect your declared inventory`);
  lines.push(`nix run path:.#nixberry -- list`);
  lines.push(``);
  for (const t of targets) {
    if (t.backend === "rpi") {
      lines.push(`# Build system & recovery SD media for ${t.name}`);
      lines.push(`nix build path:.#nixberrySystems.${t.name}.config.system.build.toplevel`);
      lines.push(`nix build path:.#nixberryImages.${t.name}`);
      lines.push(`ls -lh result/sd-image/`);
    } else if (t.luks) {
      lines.push(`# Prepare encrypted disk image for ${t.name} (prompts for LUKS passphrase locally)`);
      lines.push(`NIXBERRY_RECIPE="$PWD" nix run path:.#nixberry -- prepare-image ${t.name} --output ./out-${t.name}`);
    } else if (t.deploymentMethod === "iso") {
      lines.push(`# Build installer ISO for ${t.name}`);
      lines.push(`nix build path:.#nixberryInstallers.${t.name}`);
      lines.push(`ls -lh result/iso/`);
    } else {
      lines.push(`# Build disk image for ${t.name}`);
      lines.push(`nix build path:.#nixberryImages.${t.name}`);
      lines.push(`ls -lh result/`);
    }
  }
  lines.push(``);
  lines.push(`# Optional: open the local management web UI`);
  lines.push(`NIXBERRY_RECIPE="$PWD" nix run path:.#nixberry-ui`);
  lines.push("```");
  lines.push(``);
  return lines.join("\n");
}

export function generateGitignore() {
  return `result\nresult-*\nout-*\nhosts.local.nix\nadmin.pub\n`;
}

export function generateProjectFiles(state) {
  const files = {
    "flake.nix": generateFlakeNix(state),
    "README.md": generateReadme(state),
    ".gitignore": generateGitignore(),
  };
  if (state.includeCiWorkflow) {
    files[".github/workflows/build.yml"] = generateGitHubWorkflow(state);
  }
  return files;
}

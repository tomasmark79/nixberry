import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { createDefaultTarget } from "../src/presets.js";
import { generateProjectFiles, validateRecipe } from "../src/generator.js";
import { buildZip } from "../src/zip.js";
import { orderedFilePaths, pushRecipeToGitHub, toBase64Utf8 } from "../src/github.js";
import { isValidAttrPath, searchNixpkgs } from "../src/nixpkgs-search.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "../..");
const TEST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA web-test";

function sampleTargets() {
  return [
    createDefaultTarget({
      name: "homelab-01",
      backend: "proxmox",
      rootFilesystem: "btrfs",
      mac: "52:54:00:aa:10:01",
      packages: ["tmux", "curl", "jq"],
      extraPorts: "8080",
    }),
    createDefaultTarget({
      name: "rpi-vault",
      backend: "rpi",
      rootFilesystem: "btrfs",
      luks: true,
      luksPort: 2222,
      hardwareSerial: "10000000deadbeef",
      installerAddress: "192.168.1.60",
      address: "192.168.1.60/24",
      gateway: "192.168.1.1",
      dns: "192.168.1.1, 1.1.1.1",
      lanMac: "2c:cf:67:aa:bb:01",
      diskDevice: "/dev/disk/by-id/usb-SAMSUNG-SSD-01",
      diskSerial: "S64HNS0T123456",
      rootGiB: 64,
      packages: ["tmux", "vim"],
    }),
    createDefaultTarget({
      name: "rpi-retro",
      backend: "rpi",
      role: "retrogaming",
      hardwareSerial: "10000000cafebabe",
      installerAddress: "192.168.1.70",
      address: "192.168.1.70/24",
      gateway: "192.168.1.1",
      dns: "192.168.1.1",
      lanMac: "2c:cf:67:aa:bb:02",
      diskDevice: "/dev/disk/by-id/usb-RETRO-SSD-01",
      diskSerial: "RETROSSD001",
      rootGiB: 64,
    }),
    createDefaultTarget({
      name: "vm-sandbox",
      backend: "virtualbox",
      diskGiB: 16,
      mac: "52:54:00:aa:20:01",
      packages: ["curl", "vim", "tmux"],
    }),
  ];
}

test("default and sample targets validate with zero errors", () => {
  const state = {
    projectName: "preset-check",
    nixberryUrl: `path:${repoRoot}`,
    adminKeysText: TEST_KEY,
    includeCiWorkflow: true,
    targets: sampleTargets(),
  };
  const errors = validateRecipe(state);
  assert.deepEqual(errors, []);
});

test("validation catches common user mistakes", () => {
  const errors = validateRecipe({
    projectName: "bad",
    adminKeysText: "# only comment\n",
    targets: [
      {
        name: "Bad_Name",
        backend: "libvirt",
        role: "default",
        luks: true,
        luksPort: 22,
        mac: "not-a-mac",
      },
      {
        name: "rpi-way-too-long-name",
        backend: "rpi",
        role: "default",
        hardwareSerial: "short",
        installerAddress: "192.168.79.1",
        address: "invalid",
        gateway: "invalid",
        dns: "",
        lanMac: "zz:zz",
        diskDevice: "/dev/sda",
        diskSerial: "",
      },
    ],
  });
  assert.ok(errors.some((e) => e.includes("SSH public key")));
  assert.ok(errors.some((e) => e.includes("Bad_Name")));
  assert.ok(errors.some((e) => e.includes("different from port 22")));
  assert.ok(errors.some((e) => e.includes("≤ 11 characters")));
  assert.ok(errors.some((e) => e.includes("hardwareSerial")));
  assert.ok(errors.some((e) => e.includes("192.168.79.1")));
  assert.ok(errors.some((e) => e.includes("/dev/disk/by-id/")));
});

test("ZIP builder produces a valid archive readable by Python zipfile", () => {
  const state = {
    projectName: "zip-test",
    nixberryUrl: "github:tomasmark79/nixberry",
    adminKeysText: TEST_KEY,
    includeCiWorkflow: true,
    targets: [createDefaultTarget()],
  };
  const files = generateProjectFiles(state);
  const zipBytes = buildZip(files);

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "nixberry-web-zip-"));
  try {
    const zipPath = path.join(tmp, "recipe.zip");
    fs.writeFileSync(zipPath, zipBytes);
    const out = execFileSync(
      "python3",
      [
        "-c",
        `import json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    print(json.dumps({name: z.read(name).decode("utf-8") for name in z.namelist()}))`,
        zipPath,
      ],
      { encoding: "utf-8" }
    );
    const extracted = JSON.parse(out);
    assert.deepEqual(extracted, files);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("GitHub pusher creates new repo, updates existing repo with sha, and uploads workflow last", async () => {
  const sample = "NixBerry — A–Z český test";
  const decoded = Buffer.from(toBase64Utf8(sample), "base64").toString("utf-8");
  assert.equal(decoded, sample);

  const calls = [];
  let repoExists = false;
  const mockFetch = async (url, opts) => {
    const method = opts.method || "GET";
    calls.push({ url, method, body: opts.body ? JSON.parse(opts.body) : null });
    if (url.endsWith("/user")) {
      return { ok: true, status: 200, text: async () => JSON.stringify({ login: "alice" }) };
    }
    if (url.endsWith("/repos/alice/my-fleet") && method === "GET") {
      if (!repoExists) return { ok: false, status: 404, text: async () => JSON.stringify({ message: "Not Found" }) };
      return { ok: true, status: 200, text: async () => JSON.stringify({ html_url: "https://github.com/alice/my-fleet", default_branch: "main" }) };
    }
    if (url.endsWith("/user/repos") && method === "POST") {
      repoExists = true;
      return {
        ok: true,
        status: 201,
        text: async () => JSON.stringify({ html_url: "https://github.com/alice/my-fleet", default_branch: "main" }),
      };
    }
    if (url.includes("/contents/") && method === "GET") {
      return { ok: true, status: 200, text: async () => JSON.stringify({ sha: "abc123sha" }) };
    }
    return { ok: true, status: 201, text: async () => JSON.stringify({}) };
  };

  const files = {
    ".github/workflows/build.yml": "name: Build\n",
    "flake.nix": "{ }\n",
    "README.md": "# Test — A–Z\n",
  };
  assert.equal(orderedFilePaths(files).at(-1), ".github/workflows/build.yml");

  // 1st push: creates repo
  const created = await pushRecipeToGitHub({
    token: "ghp_test123",
    repoName: "my-fleet",
    isPrivate: true,
    files,
    fetchImpl: mockFetch,
  });
  assert.equal(created.fullName, "alice/my-fleet");
  assert.equal(created.updated, false);
  assert.equal(created.actionsUrl, "https://github.com/alice/my-fleet/actions");
  assert.ok(calls.at(-1).url.endsWith("/contents/.github/workflows/build.yml"));

  // 2nd push: updates existing repo with sha instead of failing
  calls.length = 0;
  const updated = await pushRecipeToGitHub({
    token: "ghp_test123",
    repoName: "my-fleet",
    isPrivate: true,
    files,
    fetchImpl: mockFetch,
  });
  assert.equal(updated.updated, true);
  const puts = calls.filter((c) => c.method === "PUT");
  assert.equal(puts.length, 3);
  assert.equal(puts[0].body.sha, "abc123sha");
  assert.ok(puts.at(-1).url.endsWith("/contents/.github/workflows/build.yml"));
});

test("nixpkgs search filters by architecture and validates attribute paths", async () => {
  assert.equal(isValidAttrPath("htop"), true);
  assert.equal(isValidAttrPath("python3Packages.requests"), true);
  assert.equal(isValidAttrPath("bad;rm -rf /"), false);

  let sentBody = null;
  const mockFetch = async (_url, opts) => {
    sentBody = JSON.parse(opts.body);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        hits: {
          hits: [
            { _source: { package_attr_name: "btop", package_pversion: "1.4.0", package_description: "Resource monitor" } },
            { _source: { package_attr_name: "bad name!", package_pversion: "1.0", package_description: "Invalid" } },
          ],
        },
      }),
    };
  };

  const results = await searchNixpkgs("btop", { arch: "aarch64-linux", fetchImpl: mockFetch });
  assert.deepEqual(sentBody.query.bool.must[1], { term: { package_platforms: "aarch64-linux" } });
  assert.deepEqual(results, [{ attr: "btop", version: "1.4.0", description: "Resource monitor" }]);
});

test("sync-metadata.py includes public roles and excludes private configurations", () => {
  execFileSync("python3", [path.join(repoRoot, "web/sync-metadata.py")], { encoding: "utf-8" });
  const meta = JSON.parse(fs.readFileSync(path.join(repoRoot, "web/src/metadata.json"), "utf-8"));
  assert.ok(meta.configurations.includes("default"));
  assert.ok(meta.configurations.includes("router"));
  assert.ok(meta.configurations.includes("retrogaming"));
  for (const priv of ["broucek", "broucek-vm", "nixon-rpi"]) {
    assert.ok(!meta.configurations.includes(priv), `Private configuration ${priv} must be excluded`);
  }
});

test("generated multi-target flake evaluates cleanly with real NixBerry", () => {
  const state = {
    projectName: "full-web-eval",
    nixberryUrl: `path:${repoRoot}`,
    adminKeysText: TEST_KEY,
    includeCiWorkflow: true,
    targets: sampleTargets(),
  };
  const files = generateProjectFiles(state);
  assert.ok(files["flake.nix"]);
  assert.ok(files["README.md"]);
  assert.ok(files["README.md"].includes("unzip full-web-eval.zip -d full-web-eval"));
  assert.ok(files["README.md"].includes("git push -u origin main"));
  assert.ok(files["README.md"].includes("qm importdisk"));
  assert.ok(files["README.md"].includes("ssh -p 2222"));
  assert.ok(files["README.md"].includes("Raspberry Pi Imager"));
  assert.ok(files["README.md"].includes("nix run path:.#nixberry -- list"));
  assert.ok(files["README.md"].includes("nix build path:.#nixberryImages.homelab-01"));
  assert.ok(files[".gitignore"]);
  assert.ok(files[".github/workflows/build.yml"]);
  assert.ok(!files[".github/workflows/build.yml"].includes("--no-write-lock-file"));
  assert.ok(files[".github/workflows/build.yml"].includes("cp -rL out-homelab-01/. artifacts/homelab-01/"));
  assert.ok(files[".github/workflows/build.yml"].includes("nixosConfigurations.nixberry-rpi-installer.config.system.build.sdImage"));

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "nixberry-web-nix-"));
  try {
    for (const [rel, content] of Object.entries(files)) {
      const full = path.join(tmp, rel);
      fs.mkdirSync(path.dirname(full), { recursive: true });
      fs.writeFileSync(full, content);
    }
    const expr = `
      let f = builtins.getFlake ${JSON.stringify("path:" + tmp)}; in {
        targets = builtins.attrNames f.nixberryDeployment.targets;
        homelabDrv = f.nixberrySystems.homelab-01.config.system.build.toplevel.drvPath;
        homelabPorts = f.nixberrySystems.homelab-01.config.networking.firewall.allowedTCPPorts;
        rpiVaultDrv = f.nixberrySystems.rpi-vault.config.system.build.toplevel.drvPath;
        rpiVaultEarlyKeys = f.nixberrySystems.rpi-vault.config.boot.initrd.network.ssh.authorizedKeys;
        rpiRetroDrv = f.nixberrySystems.rpi-retro.config.system.build.toplevel.drvPath;
        sandboxDrv = f.nixberrySystems.vm-sandbox.config.system.build.toplevel.drvPath;
      }
    `;
    const out = execFileSync(
      "nix",
      ["eval", "--impure", "--json", "--expr", expr],
      { encoding: "utf-8" }
    );
    const data = JSON.parse(out);
    assert.deepEqual(
      data.targets.sort(),
      ["homelab-01", "rpi-retro", "rpi-vault", "vm-sandbox"]
    );
    assert.ok(data.homelabPorts.includes(8080));
    assert.ok(data.homelabDrv.endsWith(".drv"));
    assert.ok(data.rpiVaultDrv.endsWith(".drv"));
    assert.ok(data.rpiRetroDrv.endsWith(".drv"));
    assert.ok(data.sandboxDrv.endsWith(".drv"));
    assert.deepEqual(data.rpiVaultEarlyKeys, [
      `restrict,pty,command="systemctl default" ${TEST_KEY}`,
    ]);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

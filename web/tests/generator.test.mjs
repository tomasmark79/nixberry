import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { STARTER_PRESETS } from "../src/presets.js";
import { generateProjectFiles, validateRecipe } from "../src/generator.js";
import { buildZip } from "../src/zip.js";
import { orderedFilePaths, pushRecipeToGitHub, toBase64Utf8 } from "../src/github.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "../..");
const TEST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA web-test";

test("all starter presets validate with zero errors", () => {
  const state = {
    projectName: "preset-check",
    nixberryUrl: `path:${repoRoot}`,
    adminKeysText: TEST_KEY,
    includeCiWorkflow: true,
    targets: STARTER_PRESETS.map((p) => structuredClone(p.target)),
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
    targets: [structuredClone(STARTER_PRESETS[0].target)],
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

test("GitHub pusher encodes UTF-8 and uploads workflow last", async () => {
  const sample = "NixBerry — A–Z český test";
  const decoded = Buffer.from(toBase64Utf8(sample), "base64").toString("utf-8");
  assert.equal(decoded, sample);

  const calls = [];
  const mockFetch = async (url, opts) => {
    calls.push({ url, method: opts.method || "GET", body: opts.body ? JSON.parse(opts.body) : null });
    if (url.endsWith("/user")) {
      return { ok: true, status: 200, text: async () => JSON.stringify({ login: "alice" }) };
    }
    if (url.endsWith("/user/repos")) {
      return {
        ok: true,
        status: 201,
        text: async () => JSON.stringify({ html_url: "https://github.com/alice/my-fleet" }),
      };
    }
    return { ok: true, status: 201, text: async () => JSON.stringify({}) };
  };

  const files = {
    ".github/workflows/build.yml": "name: Build\n",
    "flake.nix": "{ }\n",
    "README.md": "# Test — A–Z\n",
  };
  assert.equal(orderedFilePaths(files).at(-1), ".github/workflows/build.yml");

  const res = await pushRecipeToGitHub({
    token: "ghp_test123",
    repoName: "my-fleet",
    isPrivate: true,
    files,
    fetchImpl: mockFetch,
  });
  assert.equal(res.fullName, "alice/my-fleet");
  assert.equal(res.actionsUrl, "https://github.com/alice/my-fleet/actions");
  assert.equal(calls.length, 5);
  assert.ok(calls.at(-1).url.endsWith("/contents/.github/workflows/build.yml"));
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
    targets: STARTER_PRESETS.map((p) => structuredClone(p.target)),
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
        homelabCaddy = f.nixberrySystems.homelab-01.config.services.caddy.enable;
        homelabDocker = f.nixberrySystems.homelab-01.config.virtualisation.docker.enable;
        rpiVaultDrv = f.nixberrySystems.rpi-vault.config.system.build.toplevel.drvPath;
        rpiVaultEarlyKeys = f.nixberrySystems.rpi-vault.config.boot.initrd.network.ssh.authorizedKeys;
        rpiRetroDrv = f.nixberrySystems.rpi-retro.config.system.build.toplevel.drvPath;
        sandboxDrv = f.nixberrySystems.vm-sandbox.config.system.build.toplevel.drvPath;
        sandboxNginx = f.nixberrySystems.vm-sandbox.config.services.nginx.enable;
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
    assert.equal(data.homelabCaddy, true);
    assert.equal(data.homelabDocker, true);
    assert.equal(data.sandboxNginx, true);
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

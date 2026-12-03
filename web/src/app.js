import {
  BACKEND_META,
  PACKAGE_BLOCKS,
  createDefaultTarget,
} from "./presets.js";
import {
  generateProjectFiles,
  platformArtifactGuide,
  projectSlug,
  validateRecipe,
} from "./generator.js";
import { buildZip } from "./zip.js";
import { GITHUB_TOKEN_URL, pushRecipeToGitHub } from "./github.js";
import { searchNixpkgs } from "./nixpkgs-search.js";

const PRIVATE_ROLES = new Set(["broucek", "broucek-vm", "nixon-rpi"]);

let availableRoles = [];

function applyMetadataRoles(meta) {
  if (!meta || !Array.isArray(meta.configurations)) return;
  const descriptions = meta.configurationDescriptions || {};
  availableRoles = meta.configurations
    .filter((id) => !PRIVATE_ROLES.has(id))
    .map((id) => ({
      id,
      label: id,
      desc: descriptions[id] || `configurations/${id}.nix`,
    }));
}

const DEFAULT_KEY =
  "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA replace-with-your-key";

function makeUniqueName(base, existing) {
  const taken = new Set(existing.map((t) => t.name));
  if (!taken.has(base)) return base;
  let i = 2;
  while (taken.has(`${base}-${i}`)) i += 1;
  return `${base}-${i}`;
}

function randomMac(prefix = "52:54:00") {
  const hex = () => Math.floor(Math.random() * 256).toString(16).padStart(2, "0");
  return `${prefix}:${hex()}:${hex()}:${hex()}`;
}

const state = {
  projectName: "my-nixberry-fleet",
  nixberryUrl: "github:tomasmark79/nixberry",
  adminKeysText: DEFAULT_KEY,
  includeCiWorkflow: true,
  targets: [createDefaultTarget()],
  selectedIndex: 0,
  activeFile: "flake.nix",
  guideMode: "github",
  pkgQuery: "",
  pkgResults: [],
  pkgStatus: "",
};

let pkgSearchTimer = null;
let pkgAbortController = null;

const els = {
  versionBadge: document.getElementById("version-badge"),
  targetList: document.getElementById("target-list"),
  projectName: document.getElementById("project-name"),
  adminKeys: document.getElementById("admin-keys"),
  includeCi: document.getElementById("include-ci"),
  editorContent: document.getElementById("editor-content"),
  validationBanner: document.getElementById("validation-banner"),
  fileTabs: document.getElementById("file-tabs"),
  codeView: document.getElementById("code-view"),
  codePreview: document.getElementById("code-preview"),
  guideView: document.getElementById("guide-view"),
  statusToast: document.getElementById("status-toast"),
  addTargetBtn: document.getElementById("add-target-btn"),
  copyFileBtn: document.getElementById("copy-file-btn"),
  downloadZipTop: document.getElementById("download-zip-top"),
  pushGithubTop: document.getElementById("push-github-top"),
  themeToggle: document.getElementById("theme-toggle"),
  likeBtn: document.getElementById("like-btn"),
  likeCount: document.getElementById("like-count"),
  previewResizer: document.getElementById("preview-resizer"),
  ghModal: document.getElementById("github-modal"),
  ghClose: document.getElementById("github-close"),
  ghRepoName: document.getElementById("gh-repo-name"),
  ghPrivate: document.getElementById("gh-private"),
  ghToken: document.getElementById("gh-token"),
  ghTokenLink: document.getElementById("gh-token-link"),
  ghWarn: document.getElementById("github-validation-warn"),
  ghStatus: document.getElementById("gh-status"),
  ghResult: document.getElementById("gh-result"),
  ghSubmit: document.getElementById("gh-submit"),
};

let toastTimer = null;
function showToast(msg) {
  els.statusToast.textContent = msg;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    els.statusToast.textContent = "";
  }, 2400);
}

function platformIconSvg(platform, size = 20) {
  let inner = `<rect x="3" y="4" width="18" height="16" rx="3" /><path d="M3 12h18m-14-4h1m-1 8h1" />`;
  if (platform === "rpi") {
    inner = `
      <g stroke="var(--green)">
        <rect x="2" y="4" width="19" height="16" rx="3" />
        <path d="M5 7h7" stroke-dasharray="1 2" />
        <rect x="7" y="10" width="6" height="6" rx="1" fill="var(--green-soft)" />
      </g>
      <path d="M17 7h5v4h-5z M17 13h5v4h-5z" fill="var(--bg-elev)" />`;
  } else if (platform === "hyperv") {
    inner = `<path d="m2 5 8-1v8H2zm10-1.3L22 2v10H12zM2 14h8v6l-8-1zm10 0h10v8l-10-1.7z" fill="var(--accent-text)" stroke="none" />`;
  } else if (platform === "virtualbox") {
    inner = `
      <g stroke="var(--accent-text)">
        <path d="m12 2 9 5v10l-9 5-9-5V7z" />
        <path d="m3 7 9 5 9-5m-9 5v10M7.5 4.5l9 5" />
      </g>`;
  } else if (platform === "vmware") {
    inner = `
      <rect x="2.5" y="4" width="12" height="11" rx="2" stroke="var(--accent-text)" />
      <rect x="9.5" y="10" width="12" height="11" rx="2" stroke="var(--purple)" fill="var(--bg-elev)" />`;
  } else if (platform === "proxmox") {
    inner = `
      <path d="m2 4 5 0 6 7-3 3zm9 12 3-3 8 8h-6z" fill="var(--text-muted)" stroke="none" />
      <path d="M2 21 17 4h5L7 21z" fill="var(--amber)" stroke="none" />`;
  } else if (platform === "libvirt") {
    inner = `
      <g stroke="var(--purple)">
        <rect x="5.5" y="5.5" width="13" height="13" rx="3" />
        <path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3" />
        <path d="m10 9 5 3-5 3z" fill="var(--purple)" stroke="none" />
      </g>`;
  }
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" class="platform-icon" aria-hidden="true" focusable="false">${inner}</svg>`;
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderSidebar() {
  els.targetList.innerHTML = "";
  state.targets.forEach((t, idx) => {
    const meta = BACKEND_META[t.backend];
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `target-item ${idx === state.selectedIndex ? "active" : ""}`;
    btn.innerHTML = `
      <div class="target-row">
        ${platformIconSvg(t.backend, 18)}
        <div class="target-meta">
          <span class="target-name">${escapeHtml(t.name)}</span>
          <span class="target-sub">${escapeHtml(meta ? meta.short : t.backend)} · ${escapeHtml(t.role)}${t.luks ? " · LUKS" : ""}</span>
        </div>
      </div>
    `;
    btn.addEventListener("click", () => {
      state.selectedIndex = idx;
      renderAll();
    });
    els.targetList.appendChild(btn);
  });
}

function renderEditor() {
  const t = state.targets[state.selectedIndex];
  if (!t) {
    els.editorContent.innerHTML = `<div class="card"><p class="hint">No target selected. Click "+ Add" or choose a preset on the left.</p></div>`;
    return;
  }

  const isRpi = t.backend === "rpi";
  const targetArch = isRpi ? "aarch64-linux" : "x86_64-linux";
  const selectedPackages = new Set(t.packages || []);
  const builtinPkgIds = new Set(PACKAGE_BLOCKS.map((p) => p.id));
  const extraSelectedPackages = (t.packages || []).filter((id) => !builtinPkgIds.has(id));

  els.editorContent.innerHTML = `
    <div class="card">
      <div class="card-head">
        <span class="card-title">1. Target &amp; Platform</span>
        ${state.targets.length > 1 ? `<button id="remove-target-btn" class="btn btn-sm btn-danger" type="button">Remove target</button>` : ""}
      </div>
      <div class="grid-2" style="margin-bottom: 12px;">
        <label class="field">
          <span>Target name / hostname</span>
          <input id="f-name" type="text" class="mono" value="${escapeHtml(t.name)}" />
          <small class="hint">${isRpi ? "Max 11 chars recommended for ext4 rootLabel." : "Lowercase letters, digits and hyphens."}</small>
        </label>
        <label class="field">
          <span>Root filesystem</span>
          <select id="f-fs">
            <option value="ext4" ${t.rootFilesystem === "ext4" ? "selected" : ""}>ext4 (simple, default)</option>
            <option value="btrfs" ${t.rootFilesystem === "btrfs" ? "selected" : ""}>btrfs (snapshots &amp; subvolumes)</option>
          </select>
        </label>
      </div>
      <div class="choice-grid" id="backend-choices">
        ${Object.entries(BACKEND_META)
          .map(
            ([id, m]) => `
          <button type="button" class="choice-card ${t.backend === id ? "selected" : ""}" data-backend="${id}">
            <div class="choice-head">
              ${platformIconSvg(id, 20)}
              <span class="choice-title">${escapeHtml(m.label)}</span>
            </div>
            <span class="choice-sub">${escapeHtml(m.artifact)}</span>
          </button>
        `
          )
          .join("")}
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <span class="card-title">2. Base Role</span>
      </div>
      <div class="choice-grid" id="role-choices">
        ${availableRoles.map(
          (r) => `
          <button type="button" class="choice-card ${t.role === r.id ? "selected" : ""}" data-role="${r.id}">
            <span class="choice-title">${escapeHtml(r.label)}</span>
            <span class="choice-sub">${escapeHtml(r.desc)}</span>
          </button>
        `
        ).join("")}
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <span class="card-title">3. Extra Packages &amp; Ports (Optional)</span>
      </div>
      <p class="hint" style="margin-bottom: 10px;">Adding extra packages or firewall ports generates a custom NixOS module in your flake.</p>
      <div class="chip-wrap" id="package-chips" style="margin-bottom: 10px;">
        ${PACKAGE_BLOCKS.map(
          (p) => `
          <button type="button" class="chip mono ${selectedPackages.has(p.id) ? "selected" : ""}" data-pkg="${p.id}">
            ${escapeHtml(p.label)}
          </button>
        `
        ).join("")}
        ${extraSelectedPackages
          .map(
            (id) => `
          <button type="button" class="chip mono selected" data-pkg="${escapeHtml(id)}" title="Click to remove">
            ${escapeHtml(id)} ×
          </button>
        `
          )
          .join("")}
      </div>
      <div class="pkg-search-box">
        <div class="pkg-search-head">
          <span class="hint">Live NixOS package catalog (<code class="mono">${escapeHtml(targetArch)}</code>)</span>
          <a href="https://search.nixos.org/packages" target="_blank" rel="noopener noreferrer">search.nixos.org ↗</a>
        </div>
        <input
          id="f-pkg-search"
          type="text"
          class="mono"
          placeholder="Search 100,000+ NixOS packages (e.g. btop, ffmpeg, jellyfin, git-lfs)…"
          value="${escapeHtml(state.pkgQuery)}"
        />
        <div id="pkg-results" class="pkg-results"></div>
      </div>
      <label class="field">
        <span>Extra open TCP firewall ports (comma-separated)</span>
        <input id="f-extra-ports" type="text" class="mono" placeholder="e.g. 8080, 8443" value="${escapeHtml(t.extraPorts || "")}" />
      </label>
    </div>

    <div class="card">
      <div class="card-head">
        <span class="card-title">4. Hardware, Networking &amp; Security</span>
      </div>
      ${
        isRpi
          ? `
        <div class="grid-2" style="margin-bottom: 10px;">
          <label class="field">
            <span>RPi hardware serial (16 hex chars)</span>
            <input id="f-serial" type="text" class="mono" value="${escapeHtml(t.hardwareSerial || "")}" />
            <small class="hint">On the RPi run: <code class="mono">cat /proc/device-tree/serial-number</code></small>
          </label>
          <label class="field">
            <span>Primary LAN MAC</span>
            <input id="f-lanmac" type="text" class="mono" value="${escapeHtml(t.lanMac || "")}" />
            <small class="hint">On the RPi run: <code class="mono">cat /sys/class/net/eth0/address</code></small>
          </label>
          <label class="field">
            <span>Installer IPv4 address</span>
            <input id="f-inst-ip" type="text" class="mono" value="${escapeHtml(t.installerAddress || "")}" />
            <small class="hint">Current reachable IP of the RPi (or recovery SD)</small>
          </label>
          <label class="field">
            <span>Static IPv4 / prefix</span>
            <input id="f-addr" type="text" class="mono" value="${escapeHtml(t.address || "")}" />
          </label>
          <label class="field">
            <span>Gateway IPv4</span>
            <input id="f-gw" type="text" class="mono" value="${escapeHtml(t.gateway || "")}" />
          </label>
          <label class="field">
            <span>DNS servers</span>
            <input id="f-dns" type="text" class="mono" value="${escapeHtml(t.dns || "")}" />
          </label>
          <label class="field">
            <span>SSD /dev/disk/by-id/...</span>
            <input id="f-diskdev" type="text" class="mono" value="${escapeHtml(t.diskDevice || "")}" />
            <small class="hint">On the RPi run: <code class="mono">ls -l /dev/disk/by-id/</code> (whole disk, not <code class="mono">-part*</code>)</small>
          </label>
          <label class="field">
            <span>SSD serial (lsblk)</span>
            <input id="f-diskser" type="text" class="mono" value="${escapeHtml(t.diskSerial || "")}" />
            <small class="hint">On the RPi run: <code class="mono">lsblk -dno NAME,SERIAL</code></small>
          </label>
          <label class="field">
            <span>Root partition size (GiB)</span>
            <input id="f-rootgib" type="number" min="8" max="4096" value="${Number(t.rootGiB) || 64}" />
          </label>
        </div>
      `
          : `
        <div class="grid-3" style="margin-bottom: 10px;">
          <label class="field">
            <span>Memory (MiB)</span>
            <input id="f-mem" type="number" min="512" step="512" value="${Number(t.memoryMiB) || 2048}" />
          </label>
          <label class="field">
            <span>vCPUs</span>
            <input id="f-vcpus" type="number" min="1" max="64" value="${Number(t.vcpus) || 2}" />
          </label>
          <label class="field">
            <span>Disk size (GiB)</span>
            <input id="f-disk" type="number" min="8" max="2048" value="${Number(t.diskGiB) || 32}" />
          </label>
        </div>
        <div class="grid-3" style="margin-bottom: 10px;">
          <label class="field">
            <span>MAC address</span>
            <input id="f-mac" type="text" class="mono" value="${escapeHtml(t.mac || "")}" />
          </label>
          <label class="field">
            <span>Deployment method</span>
            <select id="f-method" ${t.luks ? "disabled" : ""}>
              <option value="image" ${(t.luks || t.deploymentMethod !== "iso") ? "selected" : ""}>Prebuilt disk image</option>
              <option value="iso" ${(!t.luks && t.deploymentMethod === "iso") ? "selected" : ""}>Installer ISO</option>
            </select>
          </label>
          <label class="field">
            <span>Network mode</span>
            <select id="f-netmode">
              <option value="dhcp" ${t.networkMode !== "static" ? "selected" : ""}>DHCP</option>
              <option value="static" ${t.networkMode === "static" ? "selected" : ""}>Static IPv4</option>
            </select>
          </label>
        </div>
        ${
          t.networkMode === "static"
            ? `
          <div class="grid-3" style="margin-bottom: 10px;">
            <label class="field">
              <span>IPv4 / prefix</span>
              <input id="f-addr" type="text" class="mono" value="${escapeHtml(t.address || "")}" />
            </label>
            <label class="field">
              <span>Gateway</span>
              <input id="f-gw" type="text" class="mono" value="${escapeHtml(t.gateway || "")}" />
            </label>
            <label class="field">
              <span>DNS servers</span>
              <input id="f-dns" type="text" class="mono" value="${escapeHtml(t.dns || "")}" />
            </label>
          </div>
        `
            : ""
        }
      `
      }
      <div class="grid-2" style="align-items: center; margin-top: 8px;">
        <label class="checkbox-row">
          <input id="f-luks" type="checkbox" ${t.luks ? "checked" : ""} />
          <span>Enable LUKS root disk encryption + remote initrd SSH unlock</span>
        </label>
        ${
          t.luks
            ? `
          <label class="field">
            <span>Early-boot SSH unlock port</span>
            <input id="f-luks-port" type="number" min="1" max="65535" value="${Number(t.luksPort) || 2222}" />
          </label>
        `
            : ""
        }
      </div>
    </div>
  `;

  // Wire editor events
  const bindInput = (id, key, transform = (v) => v, rerenderEditor = false) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener("input", () => {
      t[key] = transform(el.value);
      renderSidebar();
      renderPreview();
      if (rerenderEditor) renderEditor();
    });
  };

  bindInput("f-name", "name");
  bindInput("f-fs", "rootFilesystem");
  bindInput("f-extra-ports", "extraPorts");

  if (isRpi) {
    bindInput("f-serial", "hardwareSerial");
    bindInput("f-lanmac", "lanMac");
    bindInput("f-inst-ip", "installerAddress");
    bindInput("f-addr", "address");
    bindInput("f-gw", "gateway");
    bindInput("f-dns", "dns");
    bindInput("f-diskdev", "diskDevice");
    bindInput("f-diskser", "diskSerial");
    bindInput("f-rootgib", "rootGiB", (v) => Number(v));
  } else {
    bindInput("f-mem", "memoryMiB", (v) => Number(v));
    bindInput("f-vcpus", "vcpus", (v) => Number(v));
    bindInput("f-disk", "diskGiB", (v) => Number(v));
    bindInput("f-mac", "mac");
    bindInput("f-method", "deploymentMethod");
    const netmode = document.getElementById("f-netmode");
    if (netmode) {
      netmode.addEventListener("change", () => {
        t.networkMode = netmode.value;
        renderEditor();
        renderPreview();
      });
    }
    bindInput("f-addr", "address");
    bindInput("f-gw", "gateway");
    bindInput("f-dns", "dns");
  }

  const luksEl = document.getElementById("f-luks");
  if (luksEl) {
    luksEl.addEventListener("change", () => {
      t.luks = luksEl.checked;
      if (t.luks && t.backend !== "rpi") t.deploymentMethod = "image";
      renderAll();
    });
  }
  bindInput("f-luks-port", "luksPort", (v) => Number(v));

  const removeBtn = document.getElementById("remove-target-btn");
  if (removeBtn) {
    removeBtn.addEventListener("click", () => {
      state.targets.splice(state.selectedIndex, 1);
      state.selectedIndex = Math.max(0, state.selectedIndex - 1);
      renderAll();
    });
  }

  els.editorContent.querySelectorAll("[data-backend]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextBackend = btn.dataset.backend;
      const wasRpi = t.backend === "rpi";
      t.backend = nextBackend;
      if (nextBackend === "rpi" && !wasRpi) {
        t.hardwareSerial = t.hardwareSerial || "10000000deadbeef";
        t.installerAddress = t.installerAddress || "192.168.1.60";
        t.address = t.address || "192.168.1.60/24";
        t.gateway = t.gateway || "192.168.1.1";
        t.dns = t.dns || "192.168.1.1, 1.1.1.1";
        t.lanMac = t.lanMac || randomMac("2c:cf:67");
        t.diskDevice = t.diskDevice || "/dev/disk/by-id/usb-SAMSUNG-SSD-01";
        t.diskSerial = t.diskSerial || "SSD0001";
        t.rootGiB = t.rootGiB || 64;
      } else if (nextBackend !== "rpi" && wasRpi) {
        t.memoryMiB = t.memoryMiB || 2048;
        t.vcpus = t.vcpus || 2;
        t.diskGiB = t.diskGiB || 32;
        t.mac = t.mac || randomMac("52:54:00");
        t.networkMode = t.networkMode || "dhcp";
      }
      renderAll();
    });
  });

  els.editorContent.querySelectorAll("[data-role]").forEach((btn) => {
    btn.addEventListener("click", () => {
      t.role = btn.dataset.role;
      renderAll();
    });
  });

  els.editorContent.querySelectorAll("[data-pkg]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.pkg;
      t.packages = t.packages || [];
      if (t.packages.includes(id)) {
        t.packages = t.packages.filter((p) => p !== id);
      } else {
        t.packages.push(id);
      }
      renderAll();
    });
  });

  const pkgResultsEl = document.getElementById("pkg-results");
  const renderPkgResults = () => {
    if (!pkgResultsEl) return;
    if (state.pkgStatus) {
      pkgResultsEl.innerHTML = `<span class="hint">${escapeHtml(state.pkgStatus)}</span>`;
      return;
    }
    if (!state.pkgQuery.trim()) {
      pkgResultsEl.innerHTML = "";
      return;
    }
    if (state.pkgResults.length === 0) {
      pkgResultsEl.innerHTML = `<span class="hint">No matching packages for ${escapeHtml(targetArch)}.</span>`;
      return;
    }
    const currentSet = new Set(t.packages || []);
    pkgResultsEl.innerHTML = state.pkgResults
      .map((item) => {
        const added = currentSet.has(item.attr);
        return `
          <div class="pkg-row">
            <div class="pkg-row-info">
              <div class="pkg-row-name">${escapeHtml(item.attr)}<span class="pkg-row-ver">${escapeHtml(item.version)}</span></div>
              <div class="pkg-row-desc">${escapeHtml(item.description || "No description")}</div>
            </div>
            <button type="button" class="btn btn-sm ${added ? "btn-primary" : "btn-ghost"}" data-search-pkg="${escapeHtml(item.attr)}">
              ${added ? "Added ✓" : "+ Add"}
            </button>
          </div>
        `;
      })
      .join("");
    pkgResultsEl.querySelectorAll("[data-search-pkg]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.searchPkg;
        t.packages = t.packages || [];
        if (t.packages.includes(id)) {
          t.packages = t.packages.filter((p) => p !== id);
        } else {
          t.packages.push(id);
        }
        renderAll();
      });
    });
  };

  renderPkgResults();

  const pkgSearchInput = document.getElementById("f-pkg-search");
  if (pkgSearchInput) {
    pkgSearchInput.addEventListener("input", () => {
      state.pkgQuery = pkgSearchInput.value;
      clearTimeout(pkgSearchTimer);
      if (pkgAbortController) pkgAbortController.abort();
      const q = state.pkgQuery.trim();
      if (!q) {
        state.pkgResults = [];
        state.pkgStatus = "";
        renderPkgResults();
        return;
      }
      state.pkgStatus = "Searching NixOS catalog…";
      renderPkgResults();
      pkgSearchTimer = setTimeout(async () => {
        pkgAbortController = new AbortController();
        try {
          const results = await searchNixpkgs(q, {
            arch: targetArch,
            signal: pkgAbortController.signal,
          });
          state.pkgResults = results;
          state.pkgStatus = "";
          renderPkgResults();
        } catch (err) {
          if (err && err.name === "AbortError") return;
          state.pkgResults = [];
          state.pkgStatus = "Search unavailable right now — you can still browse search.nixos.org.";
          renderPkgResults();
        }
      }, 250);
    });
  }
}

const GUIDE_TAB = "__guide__";

function renderGuideHtml() {
  const slug = projectSlug(state);
  const targets = state.targets || [];
  const mode = state.guideMode === "local" ? "local" : "github";

  const switcher = `
    <div class="guide-switch">
      <button type="button" class="btn btn-sm ${mode === "github" ? "btn-primary" : "btn-ghost"}" data-guide-mode="github">
        Option A: GitHub Actions (no local Nix)
      </button>
      <button type="button" class="btn btn-sm ${mode === "local" ? "btn-primary" : "btn-ghost"}" data-guide-mode="local">
        Option B: Local NixOS / Nix
      </button>
    </div>
  `;

  const targetBlocks = targets
    .map((t) => {
      const guide = platformArtifactGuide(t);
      const label = BACKEND_META[t.backend]?.label || t.backend;
      return `
        <div style="margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border);">
          <div><strong class="mono">${escapeHtml(t.name)}</strong> <span class="hint">(${escapeHtml(label)})</span></div>
          <p><strong>Artifact:</strong> <code class="mono">${escapeHtml(guide.artifact)}</code></p>
          <ul>${guide.steps.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ul>
        </div>
      `;
    })
    .join("");

  if (mode === "github") {
    return `
      ${switcher}
      ${
        !state.includeCiWorkflow
          ? `<div class="guide-note">Enable <strong>Include GitHub Actions workflow</strong> in the left sidebar so <code class="mono">.github/workflows/build.yml</code> is included.</div>`
          : ""
      }
      <div class="guide-step">
        <div class="guide-step-head"><span class="step-num">1</span><h3>Push your recipe to GitHub</h3></div>
        <p>Create a new repository and upload all files directly from your browser:</p>
        <div class="guide-actions">
          <button type="button" class="btn btn-sm btn-primary" data-guide-action="push-github">
            Push to GitHub
          </button>
        </div>
        <details class="guide-details">
          <summary>Or push manually from the downloaded ZIP</summary>
          <pre class="guide-pre">unzip ${escapeHtml(slug)}.zip -d ${escapeHtml(slug)}
cd ${escapeHtml(slug)}
git init -b main &amp;&amp; git add -A &amp;&amp; git commit -m "Initial NixBerry recipe"
git remote add origin https://github.com/&lt;YOUR-USER&gt;/${escapeHtml(slug)}.git
git push -u origin main</pre>
        </details>
      </div>

      <div class="guide-step">
        <div class="guide-step-head"><span class="step-num">2</span><h3>Download your image from GitHub Actions</h3></div>
        <ul>
          <li>Open your repository on GitHub → <strong>Actions</strong> → <strong>Build NixBerry Images</strong>.</li>
          <li>Wait for the green check mark (typically 4–6 minutes on the first build).</li>
          <li>Click the completed run, scroll down to <strong>Artifacts</strong>, and download the built archive.</li>
        </ul>
      </div>

      <div class="guide-step">
        <div class="guide-step-head"><span class="step-num">3</span><h3>Boot your target &amp; log in over SSH</h3></div>
        <p>Use the downloaded artifact for your selected target(s):</p>
        ${targetBlocks || "<p>Add a target on the left to see platform-specific boot instructions.</p>"}
        <pre class="guide-pre">ssh root@&lt;target-ip&gt;</pre>
      </div>
    `;
  }

  const localBuildCmds = targets
    .map((t) => {
      if (t.backend === "rpi") {
        return `# ${t.name} (Raspberry Pi 5 SD image)\nnix build path:.#nixberryImages.${t.name}\nls -lh result/sd-image/`;
      }
      if (t.luks) {
        return `# ${t.name} (LUKS encrypted VM — prompts for passphrase locally)\nNIXBERRY_RECIPE="$PWD" nix run path:.#nixberry -- prepare-image ${t.name} --output ./out-${t.name}`;
      }
      if (t.deploymentMethod === "iso") {
        return `# ${t.name} (Installer ISO)\nnix build path:.#nixberryInstallers.${t.name}\nls -lh result/iso/`;
      }
      return `# ${t.name} (Disk image)\nnix build path:.#nixberryImages.${t.name}\nls -lh result/`;
    })
    .join("\n\n");

  return `
    ${switcher}
    <div class="guide-step">
      <div class="guide-step-head"><span class="step-num">1</span><h3>Download &amp; extract the ZIP</h3></div>
      <p>Download the recipe and unpack it on your NixOS or Linux machine with Nix flakes enabled:</p>
      <div class="guide-actions">
        <button type="button" class="btn btn-sm btn-primary" data-guide-action="download-zip">
          Download ZIP
        </button>
      </div>
      <pre class="guide-pre">unzip ${escapeHtml(slug)}.zip -d ${escapeHtml(slug)}
cd ${escapeHtml(slug)}</pre>
      <div class="guide-note">Using <code class="mono">path:.#...</code> works immediately without running <code class="mono">git init</code>.</div>
    </div>

    <div class="guide-step">
      <div class="guide-step-head"><span class="step-num">2</span><h3>Inspect inventory &amp; build locally</h3></div>
      <pre class="guide-pre">nix run path:.#nixberry -- list

${escapeHtml(localBuildCmds)}</pre>
    </div>

    <div class="guide-step">
      <div class="guide-step-head"><span class="step-num">3</span><h3>Optional: launch the local NixBerry web UI</h3></div>
      <p>Manage targets, diffs, updates and terminals for this recipe folder locally:</p>
      <pre class="guide-pre">NIXBERRY_RECIPE="$PWD" nix run path:.#nixberry-ui</pre>
    </div>

    <div class="guide-step">
      <div class="guide-step-head"><span class="step-num">4</span><h3>Boot &amp; connect over SSH</h3></div>
      ${targetBlocks || "<p>Add a target on the left to see platform-specific boot instructions.</p>"}
      <pre class="guide-pre">ssh root@&lt;target-ip&gt;</pre>
    </div>
  `;
}

function renderPreview() {
  const errors = validateRecipe(state);
  if (errors.length > 0) {
    els.validationBanner.classList.remove("hidden");
    els.validationBanner.innerHTML = `
      <strong>Fix ${errors.length} issue${errors.length === 1 ? "" : "s"} before building:</strong>
      <ul>${errors.map((e) => `<li>${escapeHtml(e)}</li>`).join("")}</ul>
    `;
  } else {
    els.validationBanner.classList.add("hidden");
    els.validationBanner.innerHTML = "";
  }

  const files = generateProjectFiles(state);
  const fileNames = Object.keys(files);
  if (state.activeFile !== GUIDE_TAB && !fileNames.includes(state.activeFile)) {
    state.activeFile = fileNames[0];
  }

  els.fileTabs.innerHTML = "";
  for (const name of fileNames) {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = `tab ${name === state.activeFile ? "active" : ""}`;
    tab.textContent = name;
    tab.addEventListener("click", () => {
      state.activeFile = name;
      renderPreview();
    });
    els.fileTabs.appendChild(tab);
  }

  const guideTab = document.createElement("button");
  guideTab.type = "button";
  guideTab.className = `tab ${state.activeFile === GUIDE_TAB ? "active" : ""}`;
  guideTab.textContent = "How to build (A–Z)";
  guideTab.addEventListener("click", () => {
    state.activeFile = GUIDE_TAB;
    renderPreview();
  });
  els.fileTabs.appendChild(guideTab);

  if (state.activeFile === GUIDE_TAB) {
    els.codeView.classList.add("hidden");
    els.guideView.classList.remove("hidden");
    els.guideView.innerHTML = renderGuideHtml();
    els.guideView.querySelectorAll("[data-guide-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.guideMode = btn.dataset.guideMode;
        renderPreview();
      });
    });
    els.guideView.querySelectorAll("[data-guide-action='push-github']").forEach((btn) => {
      btn.addEventListener("click", openGithubModal);
    });
    els.guideView.querySelectorAll("[data-guide-action='download-zip']").forEach((btn) => {
      btn.addEventListener("click", downloadZip);
    });
    els.copyFileBtn.classList.add("hidden");
  } else {
    els.guideView.classList.add("hidden");
    els.codeView.classList.remove("hidden");
    els.codePreview.textContent = files[state.activeFile] || "";
    els.copyFileBtn.classList.remove("hidden");
  }
}

function renderAll() {
  renderSidebar();
  renderEditor();
  renderPreview();
}

function downloadZip() {
  const files = generateProjectFiles(state);
  const zipBytes = buildZip(files);
  const blob = new Blob([zipBytes], { type: "application/zip" });
  const slug = (state.projectName || "nixberry-recipe")
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, "-")
    .replace(/^-|-$/g, "") || "nixberry-recipe";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${slug}.zip`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  showToast(`Downloaded ${slug}.zip`);
}

// Global controls
els.projectName.value = state.projectName;
els.adminKeys.value = state.adminKeysText;
els.includeCi.checked = state.includeCiWorkflow;

els.projectName.addEventListener("input", () => {
  state.projectName = els.projectName.value;
  renderPreview();
});

els.adminKeys.addEventListener("input", () => {
  state.adminKeysText = els.adminKeys.value;
  renderPreview();
});

els.includeCi.addEventListener("change", () => {
  state.includeCiWorkflow = els.includeCi.checked;
  renderPreview();
});

els.addTargetBtn.addEventListener("click", () => {
  const next = createDefaultTarget({
    name: makeUniqueName("vm-node", state.targets),
    mac: randomMac("52:54:00"),
  });
  state.targets.push(next);
  state.selectedIndex = state.targets.length - 1;
  renderAll();
});

els.copyFileBtn.addEventListener("click", async () => {
  const files = generateProjectFiles(state);
  try {
    await navigator.clipboard.writeText(files[state.activeFile] || "");
    showToast(`Copied ${state.activeFile}`);
  } catch {
    showToast("Copy failed — select text manually");
  }
});

els.downloadZipTop.addEventListener("click", downloadZip);

els.ghTokenLink.href = GITHUB_TOKEN_URL;

function openGithubModal() {
  els.ghRepoName.value = projectSlug(state);
  els.ghStatus.classList.add("hidden");
  els.ghStatus.classList.remove("error");
  els.ghSubmit.textContent = "Push & Start Build";
  const errors = validateRecipe(state);
  if (errors.length > 0) {
    els.ghWarn.classList.remove("hidden");
    els.ghWarn.innerHTML = `<strong>Fix ${errors.length} validation issue(s) first before pushing.</strong>`;
  } else {
    els.ghWarn.classList.add("hidden");
    els.ghWarn.innerHTML = "";
  }
  els.ghModal.showModal();
}

els.pushGithubTop.addEventListener("click", openGithubModal);

els.ghClose.addEventListener("click", () => {
  els.ghModal.close();
});

els.ghSubmit.addEventListener("click", async () => {
  const errors = validateRecipe(state);
  if (errors.length > 0) {
    els.ghStatus.textContent = "Please fix the validation errors in your recipe first.";
    els.ghStatus.classList.remove("hidden");
    els.ghStatus.classList.add("error");
    return;
  }

  els.ghSubmit.disabled = true;
  els.ghStatus.classList.remove("hidden", "error");

  try {
    const files = generateProjectFiles(state);
    const res = await pushRecipeToGitHub({
      token: els.ghToken.value,
      repoName: els.ghRepoName.value,
      description: `${state.projectName || "NixBerry recipe"} — generated with NixBerry Studio`,
      isPrivate: els.ghPrivate.checked,
      files,
      onProgress: (msg) => {
        els.ghStatus.textContent = msg;
      },
    });
    els.ghStatus.classList.add("hidden");
    els.ghResult.classList.remove("hidden");
    els.ghResult.innerHTML = `
      <div><strong>${res.updated ? "Updated" : "Created"} ${escapeHtml(res.fullName)}!</strong> ${
        state.includeCiWorkflow
          ? "Your GitHub Actions build should start automatically in a few seconds."
          : "All recipe files have been uploaded."
      }</div>
      <div class="gh-result-links">
        <a class="btn btn-sm btn-primary" href="${escapeHtml(res.actionsUrl)}" target="_blank" rel="noopener noreferrer">
          Open GitHub Actions ↗
        </a>
        <a class="btn btn-sm" href="${escapeHtml(res.htmlUrl)}" target="_blank" rel="noopener noreferrer">
          Open Repository ↗
        </a>
      </div>
    `;
    els.ghSubmit.textContent = "Update Repo & Rebuild";
    showToast(`${res.updated ? "Updated" : "Pushed"} ${res.fullName}`);
  } catch (err) {
    els.ghStatus.textContent = err instanceof Error ? err.message : String(err);
    els.ghStatus.classList.remove("hidden");
    els.ghStatus.classList.add("error");
  } finally {
    els.ghSubmit.disabled = false;
  }
});

const THEME_STORAGE_KEY = "nixberry-studio-theme";

function systemTheme() {
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches
    ? "light"
    : "dark";
}

function effectiveTheme() {
  return document.documentElement.getAttribute("data-theme") || systemTheme();
}

function initTheme() {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") {
      document.documentElement.setAttribute("data-theme", saved);
    }
  } catch {
    // Ignore storage errors in restricted contexts.
  }
}

initTheme();

// Public like counter (one like per browser/session via localStorage + sessionStorage)
const LIKE_API_BASE = "https://abacus.jasoncameron.dev";
const LIKE_NS = "tomasmark79-nixberry";
const LIKE_KEY = "studio-likes";
const LIKE_STORAGE_KEY = "nixberry-studio-liked";

function hasAlreadyLiked() {
  try {
    return (
      localStorage.getItem(LIKE_STORAGE_KEY) === "1" ||
      sessionStorage.getItem(LIKE_STORAGE_KEY) === "1"
    );
  } catch {
    return false;
  }
}

function markLiked() {
  try {
    localStorage.setItem(LIKE_STORAGE_KEY, "1");
    sessionStorage.setItem(LIKE_STORAGE_KEY, "1");
  } catch {
    // Ignore storage errors.
  }
  if (els.likeBtn) {
    els.likeBtn.classList.add("liked");
    els.likeBtn.disabled = true;
    els.likeBtn.title = "Thanks for liking NixBerry Studio!";
  }
}

if (els.likeBtn && els.likeCount) {
  if (hasAlreadyLiked()) {
    markLiked();
  }
  fetch(`${LIKE_API_BASE}/get/${LIKE_NS}/${LIKE_KEY}`)
    .then((r) => (r.ok ? r.json() : { value: 0 }))
    .then((data) => {
      if (typeof data?.value === "number") {
        els.likeCount.textContent = String(data.value);
      }
    })
    .catch(() => {});

  els.likeBtn.addEventListener("click", async () => {
    if (hasAlreadyLiked()) return;
    markLiked();
    const current = Number(els.likeCount.textContent) || 0;
    els.likeCount.textContent = String(current + 1);
    showToast("Thanks for the like!");
    try {
      const res = await fetch(`${LIKE_API_BASE}/hit/${LIKE_NS}/${LIKE_KEY}`);
      if (res.ok) {
        const data = await res.json();
        if (typeof data?.value === "number") {
          els.likeCount.textContent = String(data.value);
        }
      }
    } catch {
      // Keep optimistic count if counter service is temporarily unreachable.
    }
  });
}

// Draggable vertical splitter for right preview panel
const PREVIEW_WIDTH_KEY = "nixberry-studio-preview-width";
const DEFAULT_PREVIEW_WIDTH = 420;

function setPreviewWidth(px) {
  const max = Math.max(320, Math.min(900, window.innerWidth - 540));
  const clamped = Math.round(Math.max(280, Math.min(max, px)));
  document.documentElement.style.setProperty("--preview-width", `${clamped}px`);
  return clamped;
}

try {
  const savedWidth = Number(localStorage.getItem(PREVIEW_WIDTH_KEY));
  if (Number.isFinite(savedWidth) && savedWidth >= 280) {
    setPreviewWidth(savedWidth);
  }
} catch {
  // Ignore storage errors.
}

if (els.previewResizer) {
  let activePointerId = null;

  els.previewResizer.addEventListener("pointerdown", (e) => {
    activePointerId = e.pointerId;
    els.previewResizer.setPointerCapture(e.pointerId);
    els.previewResizer.classList.add("dragging");
    document.body.classList.add("resizing");
  });

  els.previewResizer.addEventListener("pointermove", (e) => {
    if (activePointerId !== e.pointerId) return;
    setPreviewWidth(window.innerWidth - e.clientX);
  });

  const finishResize = (e) => {
    if (activePointerId !== e.pointerId) return;
    activePointerId = null;
    els.previewResizer.classList.remove("dragging");
    document.body.classList.remove("resizing");
    const width = setPreviewWidth(window.innerWidth - e.clientX);
    try {
      localStorage.setItem(PREVIEW_WIDTH_KEY, String(width));
    } catch {
      // Ignore storage errors.
    }
  };

  els.previewResizer.addEventListener("pointerup", finishResize);
  els.previewResizer.addEventListener("pointercancel", finishResize);

  els.previewResizer.addEventListener("dblclick", () => {
    setPreviewWidth(DEFAULT_PREVIEW_WIDTH);
    try {
      localStorage.removeItem(PREVIEW_WIDTH_KEY);
    } catch {
      // Ignore storage errors.
    }
  });
}

els.themeToggle.addEventListener("click", () => {
  const next = effectiveTheme() === "light" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", next);
  try {
    localStorage.setItem(THEME_STORAGE_KEY, next);
  } catch {
    // Ignore storage errors.
  }
});

// Load synced metadata (version + dynamic public roles) when served over HTTP(S)
fetch("./src/metadata.json")
  .then((r) => (r.ok ? r.json() : null))
  .then((meta) => {
    if (!meta) return;
    if (meta.version) {
      els.versionBadge.textContent = `v${meta.version}`;
    }
    applyMetadataRoles(meta);
    renderEditor();
  })
  .catch(() => {});

renderAll();

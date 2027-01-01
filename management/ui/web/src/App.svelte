<script>
  import { onMount } from "svelte";
  import { apiJson, closeTerminal, streamJob } from "./lib/api.js";
  import GateModal from "./lib/GateModal.svelte";
  import NewVmWizard from "./lib/NewVmWizard.svelte";
  import TerminalDrawer from "./lib/TerminalDrawer.svelte";
  import TopologyView from "./lib/TopologyView.svelte";
  import PlatformIcon from "./lib/PlatformIcon.svelte";
  import WorkflowChecklist from "./lib/WorkflowChecklist.svelte";
  import nixberryLogo from "./assets/NixBerryLogo.svg";
  import {
    extractInterfaces,
    formatBytes,
    formatDelta,
    formatTimestamp,
    groupLabel,
    platformLabel
  } from "./lib/format.js";

  let meta = $state({ recipe: "", version: "", phase: 3, readOnly: false });
  let versionBadge = $derived.by(() => {
    const v = (meta.version || "").trim();
    if (!v) return "";
    return /^\d/.test(v) ? `v${v}` : v;
  });
  let mainView = $state("fleet"); // "fleet" | "topology"
  let topologyHosts = $state({});
  let targetsMap = $state({});
  let statusMap = $state({});
  let selectedName = $state(null);
  let targetDetail = $state(null);
  let searchQuery = $state("");
  let activeTab = $state("overview");
  const THEME_STORAGE_KEY = "nixberry_ui_theme_mode";
  let lang = $state("en");
  let themeMode = $state("system");
  let systemTheme = $state(
    typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark"
  );
  let theme = $derived(themeMode === "system" ? systemTheme : themeMode);
  let loadingFleet = $state(true);
  let fleetError = $state("");

  // Per-target cached results from read-only CLI jobs
  let results = $state({});

  // Diff & Overview controls
  let overviewCheckTab = $state("verify"); // "verify" | "probe"
  const panelOptions = {
    updates: [["recipe", "Upcoming changes"], ["generations", "Last two generations"]],
    backups: [["restic", "Restic backups"], ["snapshots", "Local snapshots"]],
    diagnostics: [["doctor", "Doctor"], ["cleanup", "Cleanup preview"]]
  };
  let panelMode = $state({ updates: "recipe", backups: "restic", diagnostics: "doctor" });

  function openDiagnostics(action) {
    activeTab = "diagnostics";
    panelMode.diagnostics = action;
    runAction(action);
  }

  let diffFilter = $state("ALL");
  let showRawDiff = $state(false);

  // Restic independent storage access (--backup-access) per target (paths only, never secret contents)
  const BACKUP_ACCESS_STORAGE_KEY = "nixberry_ui_backup_access";
  let backupAccessByTarget = $state({});
  let independentBackupCheck = $state(true);
  let backupMaxAgeSeconds = $state("129600");

  // Command & Log Drawer + Embedded Terminal
  const DRAWER_HEIGHT_STORAGE_KEY = "nixberry_ui_drawer_height";
  let drawerOpen = $state(false);
  let drawerMode = $state("logs"); // "logs" | "terminal"
  let drawerView = $state("stderr");
  let drawerHeight = $state(240);
  let drawerResizing = $state(false);
  let drawerAutoFollow = $state(true);
  let drawerLogEl = $state(null);
  let jobs = $state([]);
  let selectedJobId = $state(null);
  let terminalSessions = $state([]);
  let activeTerminalId = $state(null);
  let unlockAddressInput = $state("");
  let rpiAddressInput = $state("");
  let rpiLocalDiskInput = $state("");
  let rpiEraseExisting = $state(false);
  let runningTerminalCount = $derived(terminalSessions.filter((s) => s.status === "running").length);

  $effect(() => {
    if (!drawerOpen || drawerMode !== "logs" || !drawerLogEl || !drawerAutoFollow) return;
    void [drawerView, activeJob?.id, activeJob?.stderr, activeJob?.stdout];
    queueMicrotask(() => {
      if (drawerLogEl && drawerAutoFollow) {
        drawerLogEl.scrollTop = drawerLogEl.scrollHeight;
      }
    });
  });

  function onDrawerLogScroll() {
    if (!drawerLogEl) return;
    const distanceFromBottom = drawerLogEl.scrollHeight - drawerLogEl.scrollTop - drawerLogEl.clientHeight;
    drawerAutoFollow = distanceFromBottom <= 36;
  }

  function startDrawerResize(event) {
    event.preventDefault();
    event.stopPropagation();
    drawerResizing = true;
    const maxHeight = () => Math.max(200, Math.round(window.innerHeight * 0.82));
    const onMove = (e) => {
      const next = window.innerHeight - e.clientY;
      if (next > 72 && !drawerOpen) {
        drawerOpen = true;
      }
      if (drawerOpen) {
        drawerHeight = Math.max(140, Math.min(maxHeight(), Math.round(next)));
      }
    };
    const onUp = () => {
      drawerResizing = false;
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      try {
        localStorage.setItem(DRAWER_HEIGHT_STORAGE_KEY, String(drawerHeight));
      } catch {
        // Ignore storage errors
      }
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  // Command Palette
  let paletteOpen = $state(false);
  let paletteQuery = $state("");
  let paletteIndex = $state(0);
  let paletteInput = $state(null);

  // Phase 2: Plan -> Apply Gate & New VM Wizard
  let wizardOpen = $state(false);
  let exportOutputDir = $state("");
  let gateSeq = 0;
  let gate = $state({
    open: false,
    seq: 0,
    targetName: "",
    title: "",
    cliCommand: "",
    planAction: "",
    applyAction: "",
    planJobId: null,
    extraBody: {},
    destructive: false,
    confirmLabel: "Run --apply",
    checklist: [],
    planData: null,
    planLoading: false,
    planError: ""
  });

  $effect(() => {
    if (paletteOpen) {
      queueMicrotask(() => paletteInput?.focus());
    }
  });

  $effect(() => {
    void paletteQuery;
    paletteIndex = 0;
  });

  // Toast
  let toastText = $state("");
  let toastTimer = null;

  function showToast(text) {
    toastText = text;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastText = "";
    }, 2200);
  }

  function copyCli(cmd) {
    if (!cmd) return;
    navigator.clipboard?.writeText(cmd).catch(() => {});
    showToast(`Copied: ${cmd}`);
  }

  let targetNames = $derived(Object.keys(targetsMap).sort());

  let filteredGroups = $derived.by(() => {
    const q = searchQuery.trim().toLowerCase();
    const groups = {};
    for (const name of targetNames) {
      const t = targetsMap[name];
      const hay = [name, t.backend, t.configuration, t.host, platformLabel(t)].join(" ").toLowerCase();
      if (q && !hay.includes(q)) continue;
      const g = groupLabel(t);
      (groups[g] ||= []).push({ name, ...t });
    }
    return Object.entries(groups);
  });

  let selectedTarget = $derived(selectedName ? (targetDetail || targetsMap[selectedName] || null) : null);
  let selectedStatus = $derived(selectedName ? (statusMap[selectedName] || null) : null);
  let isAbsent = $derived(selectedStatus?.state === "absent");
  let isEncrypted = $derived((selectedTarget?.security?.mode || "none") !== "none");
  let canWebDeploy = $derived(
    Boolean(selectedTarget && !selectedTarget.offline && selectedTarget.backend !== "rpi" && !isEncrypted && opAvailable("reproduce"))
  );
  let luksDeployScript = $derived(
    selectedName
      ? (selectedTarget?.offline
          ? [
              `nixberry prepare-image ${selectedName}`,
              `nixberry export ${selectedName} --output ~/nixberry-${selectedName}-offline`
            ].join(" && \\\n")
          : [
              `nixberry prepare-image ${selectedName}`,
              `nixberry plan ${selectedName}`,
              `nixberry reproduce ${selectedName} --apply`,
              `nixberry verify ${selectedName}`
            ].join(" && \\\n"))
      : ""
  );
  let luksNeedsGuide = $derived(
    Boolean(selectedTarget && isEncrypted && (isAbsent || (selectedTarget.offline && selectedStatus?.state === "unconfigured")))
  );
  let targetData = $derived(selectedName ? (results[selectedName] || {}) : {});
  let effectiveOverviewCheck = $derived(
    overviewCheckTab === "probe"
      ? (targetData.probe ? "probe" : (targetData.verify ? "verify" : "probe"))
      : (targetData.verify ? "verify" : (targetData.probe ? "probe" : "verify"))
  );
  let activeJob = $derived(jobs.find((j) => j.id === selectedJobId) || jobs[0] || null);
  let drawerCommand = $derived(
    drawerMode === "terminal"
      ? (terminalSessions.find((s) => s.id === activeTerminalId)?.cmd || "")
      : (activeJob?.cmd || "")
  );
  let providerBackupEnabled = $derived(Boolean(selectedTarget?.backup?.enable));
  let needsBackupAccess = $derived(!providerBackupEnabled);
  let currentBackupAccess = $derived(selectedName ? (backupAccessByTarget[selectedName] || "") : "");
  let trimmedBackupAccess = $derived(currentBackupAccess.trim());

  let runningCount = $derived(
    Object.values(statusMap).filter((s) => s?.state === "running").length
  );

  let doctorChecks = $derived.by(() => {
    if (!selectedName) return [];
    const doc = targetData.doctor;
    if (!doc) return [];
    return doc[selectedName]?.checks || doc.checks || [];
  });

  let doctorWarnCount = $derived(
    doctorChecks.filter((c) => c.level && c.level !== "ok").length
  );

  let cleanupReport = $derived.by(() => {
    if (!selectedName) return null;
    return targetData.cleanup || null;
  });

  function setTargetResult(target, key, value) {
    results = {
      ...results,
      [target]: { ...(results[target] || {}), [key]: value }
    };
  }

  function clearTargetResults(target, keys) {
    const cur = results[target];
    if (!cur) return;
    const next = { ...cur };
    for (const k of keys) {
      delete next[k];
    }
    results = { ...results, [target]: next };
  }

  function clearFinishedJobs() {
    jobs = jobs.filter((j) => j.status === "running");
    if (!jobs.some((j) => j.id === selectedJobId)) {
      selectedJobId = jobs[0]?.id || null;
    }
  }

  function upsertJob(patch) {
    const idx = jobs.findIndex((j) => j.id === patch.id);
    if (idx === -1) {
      jobs = [patch, ...jobs];
    } else {
      const next = [...jobs];
      next[idx] = { ...next[idx], ...patch };
      jobs = next;
    }
  }

  async function loadFleet() {
    loadingFleet = true;
    fleetError = "";
    try {
      const [m, listRes, topoRes] = await Promise.all([
        apiJson("/api/meta", { lang }),
        apiJson("/api/targets", { lang }),
        apiJson("/api/topology", { lang }).catch(() => ({ hosts: {} }))
      ]);
      meta = m;
      targetsMap = listRes.targets || {};
      topologyHosts = topoRes.hosts || {};
      const names = Object.keys(targetsMap).sort();
      if (!selectedName || !targetsMap[selectedName]) {
        selectedName = names[0] || null;
      }
      if (selectedName) {
        await loadTargetDetail(selectedName);
      }
      refreshFleetStatus();
    } catch (err) {
      fleetError = err.message || String(err);
    } finally {
      loadingFleet = false;
    }
  }

  function upsertTerminalSession(patch) {
    const idx = terminalSessions.findIndex((s) => s.id === patch.id);
    const prev = idx === -1 ? null : terminalSessions[idx];
    if (idx === -1) {
      terminalSessions = [patch, ...terminalSessions];
    } else {
      const next = [...terminalSessions];
      next[idx] = { ...next[idx], ...patch };
      terminalSessions = next;
    }
    const merged = idx === -1 ? patch : { ...prev, ...patch };
    if (
      prev?.status === "running" &&
      merged.status === "exited" &&
      merged.exitCode === 0 &&
      merged.target &&
      ["reproduce", "install", "unlock"].includes(merged.mode)
    ) {
      runAction("status", { openDrawer: false, targetOverride: merged.target });
    }
  }

  async function openTerminal(target, mode = "ssh", { address = "", localDisk = "", eraseExisting = false } = {}) {
    if (!target) return;
    try {
      const body = { mode };
      if (address.trim()) {
        body.address = address.trim();
      }
      if (localDisk.trim()) {
        body.localDisk = localDisk.trim();
      }
      if (eraseExisting) {
        body.eraseExisting = true;
      }
      const session = await apiJson(`/api/targets/${encodeURIComponent(target)}/terminal`, {
        method: "POST",
        lang,
        body
      });
      upsertTerminalSession(session);
      activeTerminalId = session.id;
      drawerMode = "terminal";
      if (drawerHeight < 320) {
        drawerHeight = 320;
      }
      drawerOpen = true;
    } catch (err) {
      showToast(`Terminal (${mode}) failed: ${err.message}`);
    }
  }

  async function handleCloseTerminal(sessionId) {
    try {
      await closeTerminal(sessionId);
    } catch {
      // Session may already have ended
    }
    const next = terminalSessions.filter((s) => s.id !== sessionId);
    terminalSessions = next;
    if (activeTerminalId === sessionId) {
      activeTerminalId = next[0]?.id || null;
    }
  }

  async function loadTargetDetail(name) {
    if (!name) return;
    try {
      const res = await apiJson(`/api/targets/${encodeURIComponent(name)}`, { lang });
      if (selectedName === name) {
        targetDetail = res.target;
      }
    } catch (err) {
      showToast(`Failed to load ${name}: ${err.message}`);
    }
  }

  async function refreshFleetStatus() {
    try {
      const summary = await apiJson("/api/fleet/status", { method: "POST", lang });
      upsertJob({ ...summary, stderr: "", stdout: "", result: null });
      selectedJobId = summary.id;
      streamJob(summary.id, {
        onStderr: (line) => {
          const cur = jobs.find((j) => j.id === summary.id);
          upsertJob({ id: summary.id, stderr: cur?.stderr ? `${cur.stderr}\n${line}` : line });
        },
        onDone: (detail) => {
          upsertJob(detail);
          if (detail.result && typeof detail.result === "object") {
            statusMap = { ...statusMap, ...detail.result };
          }
        },
        onError: (err) => {
          upsertJob({ id: summary.id, status: "error", error: err.message });
        }
      });
    } catch (err) {
      showToast(`Status failed: ${err.message}`);
    }
  }

  function setBackupAccess(value) {
    if (!selectedName) return;
    const next = { ...backupAccessByTarget, [selectedName]: value };
    backupAccessByTarget = next;
    try {
      localStorage.setItem(BACKUP_ACCESS_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage quota / privacy mode errors
    }
  }

  function shellQuote(value) {
    if (/^[a-zA-Z0-9_@%+=:,./~-]+$/.test(value)) return value;
    return `'${value.replace(/'/g, "'\"'\"'")}'`;
  }

  let useIndependentBackupCheck = $derived(needsBackupAccess && independentBackupCheck && Boolean(trimmedBackupAccess));

  function backupCheckCliCmd() {
    if (!selectedName) return "";
    if (useIndependentBackupCheck) {
      const age = String(backupMaxAgeSeconds).trim() || "129600";
      return `nixberry backup-check ${selectedName} --backup-access ${shellQuote(trimmedBackupAccess)} --max-age-seconds ${age} --json`;
    }
    return `nixberry backup-check ${selectedName} --json`;
  }

  function backupsCliCmd() {
    if (!selectedName) return "";
    if (trimmedBackupAccess) {
      return `nixberry backups ${selectedName} --backup-access ${shellQuote(trimmedBackupAccess)} --json`;
    }
    return `nixberry backups ${selectedName} --json`;
  }

  function runBackups() {
    if (!selectedName) return;
    if (needsBackupAccess && !trimmedBackupAccess) {
      showToast("Enter the path to the --backup-access file (Restic does not contact the source).");
      return;
    }
    const body = trimmedBackupAccess ? { backupAccess: trimmedBackupAccess } : undefined;
    runAction("backups", { body });
  }

  function runBackupCheck() {
    if (!selectedName) return;
    if (useIndependentBackupCheck) {
      const maxAge = Number.parseInt(String(backupMaxAgeSeconds).trim(), 10);
      if (!Number.isInteger(maxAge) || maxAge < 1 || maxAge > 31536000) {
        showToast("Enter a valid max age in seconds (1–31536000).");
        return;
      }
      runAction("backup-check", { body: { backupAccess: trimmedBackupAccess, maxAgeSeconds: maxAge } });
      return;
    }
    runAction("backup-check");
  }

  async function runAction(action, { openDrawer = true, body, targetOverride = null } = {}) {
    const target = targetOverride || selectedName;
    if (!target) return;
    if (action === "verify" || action === "probe") {
      overviewCheckTab = action;
    }
    try {
      const summary = await apiJson(`/api/targets/${encodeURIComponent(target)}/run/${encodeURIComponent(action)}`, {
        method: "POST",
        lang,
        body
      });
      upsertJob({ ...summary, stderr: "", stdout: "", result: null });
      selectedJobId = summary.id;
      if (openDrawer) {
        drawerMode = "logs";
        drawerOpen = true;
      }

      streamJob(summary.id, {
        onStderr: (line) => {
          const cur = jobs.find((j) => j.id === summary.id);
          upsertJob({ id: summary.id, stderr: cur?.stderr ? `${cur.stderr}\n${line}` : line });
        },
        onDone: (detail) => {
          upsertJob(detail);
          if (detail.result !== null && detail.result !== undefined) {
            if (action === "status" && detail.result[target]) {
              statusMap = { ...statusMap, [target]: detail.result[target] };
            } else {
              setTargetResult(target, action, detail.result);
            }
          }
          if (detail.status === "ok") {
            if (action === "update-apply") {
              clearTargetResults(target, ["diff", "diffg", "update-plan"]);
              runAction("status", { openDrawer: false, targetOverride: target });
            } else if (action === "reset-apply") {
              clearTargetResults(target, ["verify", "probe", "doctor", "diff", "diffg", "plan", "reset-plan"]);
              runAction("status", { openDrawer: false, targetOverride: target });
            } else if (action === "reproduce-apply") {
              runAction("status", { openDrawer: false, targetOverride: target });
            }
          }
        },
        onError: (err) => {
          upsertJob({ id: summary.id, status: "error", error: err.message });
        }
      });
    } catch (err) {
      showToast(`Action ${action} failed: ${err.message}`);
    }
  }

  async function selectTarget(name) {
    selectedName = name;
    targetDetail = null;
    unlockAddressInput = "";
    rpiAddressInput = "";
    rpiLocalDiskInput = "";
    rpiEraseExisting = false;
    exportOutputDir = "";
    await loadTargetDetail(name);
  }

  function applyTheme(mode, effective) {
    if (mode === "system") {
      delete document.documentElement.dataset.theme;
    } else {
      document.documentElement.dataset.theme = effective;
    }
  }

  function toggleTheme() {
    const order = ["system", "light", "dark"];
    themeMode = order[(order.indexOf(themeMode) + 1) % order.length];
    try {
      if (themeMode === "system") {
        localStorage.removeItem(THEME_STORAGE_KEY);
      } else {
        localStorage.setItem(THEME_STORAGE_KEY, themeMode);
      }
    } catch {
      // Ignore storage errors
    }
    const label = themeMode === "system" ? `system (${systemTheme})` : themeMode;
    showToast(`Theme: ${label}`);
  }

  $effect(() => {
    applyTheme(themeMode, theme);
  });

  function toggleLang() {
    lang = lang === "cs" ? "en" : "cs";
    showToast(`NIXBERRY_LANG=${lang}`);
  }

  let paletteItems = $derived.by(() => {
    const q = paletteQuery.trim().toLowerCase();
    const base = [];
    if (selectedName) {
      base.push(
        { title: `Open SSH terminal (${selectedName})`, cmd: `nixberry ssh ${selectedName}`, run: () => openTerminal(selectedName, "ssh") },
        { title: `Doctor diagnostics (${selectedName})`, cmd: `nixberry doctor ${selectedName} --json`, run: () => { mainView = "fleet"; openDiagnostics("doctor"); } },
        { title: `Verify against recipe (${selectedName})`, cmd: `nixberry verify ${selectedName} --json`, run: () => runAction("verify") },
        { title: `Diff against recipe (${selectedName})`, cmd: `nixberry diff ${selectedName} --json`, run: () => { mainView = "fleet"; activeTab = "updates"; panelMode.updates = "recipe"; runAction("diff"); } },
        { title: `Diff generations (${selectedName})`, cmd: `nixberry diffg ${selectedName} --json`, run: () => { mainView = "fleet"; activeTab = "updates"; panelMode.updates = "generations"; runAction("diffg"); } },
        { title: `Update plan (${selectedName})`, cmd: `nixberry update ${selectedName} --json`, run: () => { mainView = "fleet"; activeTab = "updates"; panelMode.updates = "recipe"; openUpdateGate(); } },
        { title: `Probe (${selectedName})`, cmd: `nixberry probe ${selectedName} --json`, run: () => runAction("probe") },
        { title: `Cleanup preview (${selectedName})`, cmd: `nixberry cleanup ${selectedName} --json`, run: () => { mainView = "fleet"; openDiagnostics("cleanup"); } },
        { title: `Backup freshness (${selectedName})`, cmd: backupCheckCliCmd(), run: () => { mainView = "fleet"; activeTab = "backups"; panelMode.backups = "restic"; runBackupCheck(); } }
      );
    }
    base.push(
      { title: "Switch to Infrastructure Topology", cmd: "GET /api/topology", run: () => (mainView = "topology") },
      { title: "Switch to Fleet overview", cmd: "Fleet", run: () => (mainView = "fleet") },
      { title: "Refresh full fleet status", cmd: "nixberry status --json", run: () => refreshFleetStatus() }
    );
    for (const name of targetNames) {
      const t = targetsMap[name];
      base.push({
        title: `Switch to target: ${name}`,
        cmd: `${platformLabel(t)} · ${t.configuration || "default"}`,
        run: () => selectTarget(name)
      });
    }
    return base.filter((i) => !q || (i.title + " " + i.cmd).toLowerCase().includes(q));
  });

  function onKeydown(e) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      if (gate.open || wizardOpen) return;
      e.preventDefault();
      paletteOpen = true;
      paletteQuery = "";
      paletteIndex = 0;
    } else if (e.key === "Escape") {
      if (paletteOpen) {
        paletteOpen = false;
      } else if (gate.open) {
        gateSeq++;
        gate = { ...gate, open: false, planJobId: null };
      } else if (wizardOpen) {
        wizardOpen = false;
      }
    } else if (paletteOpen) {
      if (e.key === "Tab") {
        e.preventDefault();
        if (paletteItems.length) {
          paletteIndex = e.shiftKey
            ? (paletteIndex - 1 + paletteItems.length) % paletteItems.length
            : (paletteIndex + 1) % paletteItems.length;
        }
        paletteInput?.focus();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        paletteIndex = Math.min(paletteItems.length - 1, paletteIndex + 1);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        paletteIndex = Math.max(0, paletteIndex - 1);
      } else if (e.key === "Enter" && paletteItems[paletteIndex]) {
        e.preventDefault();
        const item = paletteItems[paletteIndex];
        paletteOpen = false;
        item.run();
      }
    }
  }

  onMount(() => {
    try {
      const savedTheme = localStorage.getItem(THEME_STORAGE_KEY);
      if (savedTheme === "light" || savedTheme === "dark") {
        themeMode = savedTheme;
      }
    } catch {
      // Ignore storage errors
    }
    const media = window.matchMedia?.("(prefers-color-scheme: light)");
    const onSchemeChange = (event) => {
      systemTheme = event.matches ? "light" : "dark";
    };
    if (media) {
      systemTheme = media.matches ? "light" : "dark";
      media.addEventListener("change", onSchemeChange);
    }
    applyTheme(themeMode, themeMode === "system" ? systemTheme : themeMode);
    try {
      const saved = JSON.parse(localStorage.getItem(BACKUP_ACCESS_STORAGE_KEY) || "{}");
      if (saved && typeof saved === "object" && !Array.isArray(saved)) {
        backupAccessByTarget = saved;
      }
    } catch {
      // Ignore malformed localStorage value
    }
    try {
      const savedHeight = Number.parseInt(localStorage.getItem(DRAWER_HEIGHT_STORAGE_KEY) || "", 10);
      if (Number.isInteger(savedHeight) && savedHeight >= 140 && savedHeight <= 900) {
        drawerHeight = savedHeight;
      }
    } catch {
      // Ignore storage errors
    }
    window.addEventListener("keydown", onKeydown);
    loadFleet();
    return () => {
      media?.removeEventListener("change", onSchemeChange);
      window.removeEventListener("keydown", onKeydown);
    };
  });

  function statusDot(name) {
    const st = statusMap[name]?.state;
    if (st === "running") return "running";
    if (st === "error") return "error";
    return "stopped";
  }

  function opAvailable(op) {
    const ops = selectedTarget?.operations;
    if (!Array.isArray(ops)) return true;
    return ops.includes(op);
  }

  async function openGate({ title, cliCommand, planAction, applyAction, extraBody = {}, destructive = false, confirmLabel = "Run --apply", checklist = [] }) {
    if (!selectedName) return;
    const target = selectedName;
    const seq = ++gateSeq;
    gate = {
      open: true,
      seq,
      targetName: target,
      title,
      cliCommand,
      planAction,
      applyAction,
      planJobId: null,
      extraBody,
      destructive,
      confirmLabel,
      checklist,
      planData: null,
      planLoading: true,
      planError: ""
    };
    try {
      const summary = await apiJson(`/api/targets/${encodeURIComponent(target)}/run/${encodeURIComponent(planAction)}`, {
        method: "POST",
        lang,
        body: extraBody
      });
      upsertJob({ ...summary, stderr: "", stdout: "", result: null });
      selectedJobId = summary.id;
      if (gate.seq === seq && summary.applyCmd) {
        gate = { ...gate, cliCommand: summary.applyCmd };
      }
      streamJob(summary.id, {
        onStderr: (line) => {
          const cur = jobs.find((j) => j.id === summary.id);
          upsertJob({ id: summary.id, stderr: cur?.stderr ? `${cur.stderr}\n${line}` : line });
        },
        onDone: (detail) => {
          upsertJob(detail);
          if (gate.seq !== seq) return;
          if (detail.status === "ok" && detail.result !== null) {
            setTargetResult(target, planAction, detail.result);
            gate = {
              ...gate,
              planJobId: detail.id,
              cliCommand: detail.applyCmd || gate.cliCommand,
              planData: detail.result,
              planLoading: false,
              planError: ""
            };
          } else {
            gate = { ...gate, planJobId: null, planLoading: false, planError: detail.error || detail.stderr || "Plan failed." };
          }
        },
        onError: (err) => {
          upsertJob({ id: summary.id, status: "error", error: err.message });
          if (gate.seq !== seq) return;
          gate = { ...gate, planJobId: null, planLoading: false, planError: err.message };
        }
      });
    } catch (err) {
      if (gate.seq !== seq) return;
      gate = { ...gate, planJobId: null, planLoading: false, planError: err.message || String(err) };
    }
  }

  function confirmGate(typedTarget) {
    const cfg = gate;
    if (!cfg.planJobId || !cfg.targetName) return;
    gate = { ...gate, open: false };
    const body = { ...cfg.extraBody, confirm: true, planJobId: cfg.planJobId };
    if (cfg.destructive) {
      body.confirmTarget = typedTarget;
    }
    runAction(cfg.applyAction, { openDrawer: true, body, targetOverride: cfg.targetName });
  }

  function openUpdateGate() {
    if (!selectedName) return;
    openGate({
      title: `System update: ${selectedName}`,
      cliCommand: `nixberry update ${selectedName} --apply --json`,
      planAction: "update-plan",
      applyAction: "update-apply",
      confirmLabel: "Run update --apply",
      checklist: [
        { tone: "ok", title: "Two-phase transfer and verification", detail: "The CLI verifies target identity, locks, and running generation before activation." },
        { tone: "info", title: "No automatic reboot", detail: "After activation, the CLI reports whether a manual reboot is required (rebootRequired)." },
        { tone: "ok", title: "Live progress in Drawer", detail: "Full stderr output streams over SSE in the Command & Log Drawer." }
      ]
    });
  }

  function openBackupGate() {
    if (!selectedName) return;
    openGate({
      title: `Encrypted backup: ${selectedName}`,
      cliCommand: `nixberry backup ${selectedName} --apply --json`,
      planAction: "backup-plan",
      applyAction: "backup-apply",
      confirmLabel: "Run backup --apply",
      checklist: [
        { tone: "ok", title: "Source generation verification", detail: "Backup requires the running generation and policy to match the recipe." },
        { tone: "info", title: "No secrets in browser", detail: "Access credentials stay on the server or in private local context." }
      ]
    });
  }

  function openSnapshotGate() {
    if (!selectedName) return;
    openGate({
      title: `Local Btrfs snapshot: ${selectedName}`,
      cliCommand: `nixberry snapshot ${selectedName} --apply --json`,
      planAction: "snapshot-plan",
      applyAction: "snapshot-apply",
      confirmLabel: "Run snapshot --apply",
      checklist: [
        { tone: "warn", title: "Brief pause of declared writers", detail: "The CLI briefly pauses declared services while capturing the Btrfs subvolume." },
        { tone: "ok", title: "Local state on source disk", detail: "A local snapshot does not replace a remote encrypted backup." }
      ]
    });
  }

  function openExportGate() {
    if (!selectedName) return;
    const outDir = exportOutputDir.trim() || `/tmp/${selectedName}-offline`;
    exportOutputDir = outDir;
    openGate({
      title: `Offline bundle export: ${selectedName}`,
      cliCommand: `nixberry export ${selectedName} --output ${shellQuote(outDir)} --json`,
      planAction: "export-plan",
      applyAction: "export-apply",
      extraBody: { output: outDir },
      confirmLabel: "Run export",
      checklist: [
        { tone: "ok", title: "New directory outside recipe", detail: `Output: ${outDir} (the CLI safely refuses existing directories).` },
        { tone: "info", title: "No hypervisor connection needed", detail: "Builds media, manifest, SHA256SUMS, and a frozen recipe." }
      ]
    });
  }

  function openResetGate() {
    if (!selectedName) return;
    openGate({
      title: `Reset VM: ${selectedName}`,
      cliCommand: `nixberry reset ${selectedName} --apply --json`,
      planAction: "reset-plan",
      applyAction: "reset-apply",
      destructive: true,
      confirmLabel: "Confirm reset --apply",
      checklist: [
        { tone: "warn", title: "Graceful shutdown and disk removal", detail: "Never escalates to force power-off and never removes shared disks." },
        { tone: "ok", title: "Declaration is preserved", detail: `File machines/vm/${selectedName}.nix is not deleted.` }
      ]
    });
  }

  function openReproduceGate() {
    if (!selectedName) return;
    openGate({
      title: `Initial VM deployment: ${selectedName}`,
      cliCommand: `nixberry reproduce ${selectedName} --apply`,
      planAction: "plan",
      applyAction: "reproduce-apply",
      confirmLabel: "Run reproduce --apply",
      checklist: [
        { tone: "ok", title: "Hypervisor pre-flight check", detail: "Verifies storage, network, MAC addresses, and that the VM does not already exist." },
        { tone: "info", title: "Create, import/install, and verify boot", detail: "The CLI creates the VM using its declared method (image/iso), boots it, and verifies disk boot." },
        { tone: "ok", title: "Live log in Drawer", detail: "Runs non-interactively with full progress in the Command & Log Drawer." }
      ]
    });
  }

  async function handleVmCreated(result, cliCommand, stderrText = "") {
    wizardOpen = false;
    showToast(`Declaration created: ${result?.target || ""}`);
    upsertJob({
      id: `job-scaffold-${Date.now()}`,
      action: "scaffold",
      target: result?.target || null,
      cmd: cliCommand,
      status: "ok",
      exitCode: 0,
      stderr: stderrText || `[nixberry] Declaration created: ${result?.path || ""}`,
      stdout: JSON.stringify(result, null, 2),
      result
    });
    drawerOpen = true;
    await loadFleet();
    if (result?.target && targetsMap[result.target]) {
      await selectTarget(result.target);
      activeTab = "deployment";
    }
  }

  function latestOkStartedAt(target, actions = []) {
    if (!target || !actions.length) return "";
    for (const j of jobs) {
      if (j.target === target && actions.includes(j.action) && j.status === "ok" && j.startedAt) {
        return j.startedAt;
      }
    }
    return "";
  }

  function stepStatus(target, { actions = [], terminalModes = [], after = "" } = {}) {
    if (!target) return "pending";
    const candidates = [];
    if (actions.length) {
      for (const j of jobs) {
        if (j.target === target && actions.includes(j.action)) {
          if (after && (j.startedAt || "") <= after) continue;
          candidates.push({
            startedAt: j.startedAt || "",
            status: j.status === "running" ? "running" : (j.status === "ok" ? "ok" : "error")
          });
          break;
        }
      }
    }
    if (terminalModes.length) {
      for (const s of terminalSessions) {
        if (s.target === target && terminalModes.includes(s.mode)) {
          if (after && (s.startedAt || "") <= after) continue;
          candidates.push({
            startedAt: s.startedAt || "",
            status: s.status === "running" ? "running" : (s.exitCode === 0 ? "ok" : "error")
          });
          break;
        }
      }
    }
    if (!candidates.length) return "pending";
    if (candidates.some((c) => c.status === "running")) return "running";
    candidates.sort((a, b) => b.startedAt.localeCompare(a.startedAt));
    return candidates[0].status;
  }

  let updateWorkflow = $derived.by(() => {
    if (!selectedName || !selectedTarget) return null;
    const name = selectedName;
    const lastUpdateAt = latestOkStartedAt(name, ["update-apply"]);
    return {
      title: "Safe System Update Workflow",
      subtitle: "Inspect changes against the recipe, check host health, apply update, then verify.",
      compact: true,
      cliScript: [
        `nixberry diff ${name}`,
        `nixberry doctor ${name}`,
        `nixberry update ${name} --apply`,
        `nixberry verify ${name}`,
        `nixberry diffg ${name}`
      ].join(" && \\\n"),
      steps: [
        {
          id: "upd-diff",
          title: "Inspect changes",
          detail: "Recipe vs. running",
          status: stepStatus(name, { actions: ["diff"] }),
          actions: [
            {
              label: "Run diff",
              disabled: !opAvailable("diff"),
              onClick: () => { panelMode.updates = "recipe"; runAction("diff"); }
            }
          ]
        },
        {
          id: "upd-pre-doctor",
          title: "Pre-update health",
          detail: "Identity, disks & services",
          status: stepStatus(name, { actions: ["doctor"] }),
          actions: [
            {
              label: "Run doctor",
              disabled: !opAvailable("doctor"),
              onClick: () => { openDiagnostics("doctor"); }
            }
          ]
        },
        {
          id: "upd-apply",
          title: "Apply update",
          detail: "Plan → confirm → activate",
          status: stepStatus(name, { actions: ["update-apply"] }),
          actions: [
            {
              label: "Update…",
              disabled: !opAvailable("update"),
              onClick: openUpdateGate
            }
          ]
        },
        {
          id: "upd-post",
          title: "Post-update check",
          detail: "Verify & generation diff",
          status: lastUpdateAt ? stepStatus(name, { actions: ["verify", "diffg"], after: lastUpdateAt }) : "pending",
          actions: [
            {
              label: "Verify",
              disabled: !opAvailable("verify"),
              onClick: () => runAction("verify")
            },
            {
              label: "Run diffg",
              disabled: !opAvailable("diffg"),
              onClick: () => { panelMode.updates = "generations"; runAction("diffg"); }
            }
          ]
        }
      ]
    };
  });

  let deploymentWorkflow = $derived.by(() => {
    if (!selectedName || !selectedTarget) return null;
    const name = selectedName;
    const isRpi = selectedTarget.backend === "rpi";
    const isOffline = Boolean(selectedTarget.offline);

    // Scenario 4: Raspberry Pi 5 (standard or LUKS)
    if (isRpi) {
      const rpiExtraFlags = [
        rpiAddressInput.trim() ? `--address ${shellQuote(rpiAddressInput.trim())}` : "",
        rpiLocalDiskInput.trim() ? `--local-disk ${shellQuote(rpiLocalDiskInput.trim())}` : "",
        rpiEraseExisting ? "--erase-existing" : ""
      ].filter(Boolean).join(" ");
      const rpiPlanCmd = [`nixberry plan ${name}`, rpiExtraFlags].filter(Boolean).join(" ");
      const rpiReproduceCmd = [`nixberry reproduce ${name} --apply`, rpiExtraFlags].filter(Boolean).join(" ");
      const rpiBody = {
        ...(rpiAddressInput.trim() ? { address: rpiAddressInput.trim() } : {}),
        ...(rpiLocalDiskInput.trim() ? { localDisk: rpiLocalDiskInput.trim() } : {}),
        ...(rpiEraseExisting ? { eraseExisting: true } : {})
      };
      const steps = [
        {
          id: "rpi-plan",
          title: "Pre-flight recovery plan",
          detail: "Verifies RPi target, recovery IP or attached SSD, and erase option without writing to disk.",
          status: stepStatus(name, { actions: ["plan"] }),
          inputs: [
            {
              type: "text",
              value: rpiAddressInput,
              placeholder: "Recovery IP (optional)",
              ariaLabel: "RPi recovery IP address",
              widthClass: "w-40",
              onChange: (v) => (rpiAddressInput = v)
            },
            {
              type: "text",
              value: rpiLocalDiskInput,
              placeholder: "/dev/disk/by-id/… (optional)",
              ariaLabel: "Local SSD device path",
              widthClass: "w-52",
              onChange: (v) => (rpiLocalDiskInput = v)
            },
            {
              type: "checkbox",
              value: rpiEraseExisting,
              label: "--erase-existing",
              onChange: (v) => (rpiEraseExisting = v)
            }
          ],
          actions: [
            {
              label: "Load plan",
              disabled: !opAvailable("plan"),
              onClick: () => runAction("plan", { body: Object.keys(rpiBody).length ? rpiBody : undefined })
            }
          ]
        },
        {
          id: "rpi-reproduce",
          title: "Reproduce / recover Raspberry Pi 5",
          detail: "Runs interactively in the local PTY terminal using the exact parameters verified in step 1.",
          status: stepStatus(name, { terminalModes: ["reproduce"] }),
          actions: [
            {
              label: "Reproduce (terminal)",
              primary: true,
              disabled: !opAvailable("reproduce"),
              onClick: () => openTerminal(name, "reproduce", {
                address: rpiAddressInput,
                localDisk: rpiLocalDiskInput,
                eraseExisting: rpiEraseExisting
              })
            }
          ]
        }
      ];
      if (isEncrypted) {
        steps.push({
          id: "rpi-unlock",
          title: "Unlock encrypted root (LUKS)",
          detail: "Unlocks initrd over SSH in the local PTY terminal.",
          status: stepStatus(name, { terminalModes: ["unlock"] }),
          inputs: [
            {
              type: "text",
              value: unlockAddressInput,
              placeholder: "IP address (optional)",
              ariaLabel: "IP address for unlock",
              widthClass: "w-44",
              onChange: (v) => (unlockAddressInput = v)
            }
          ],
          actions: [
            {
              label: "Unlock (terminal)",
              onClick: () => openTerminal(name, "unlock", { address: unlockAddressInput })
            }
          ]
        });
      }
      steps.push({
        id: "rpi-verify",
        title: "Verify live Raspberry Pi",
        detail: "Confirms SSH identity, disk layout, and running system match the recipe.",
        status: stepStatus(name, { actions: ["verify"] }),
        actions: [
          { label: "Verify", disabled: !opAvailable("verify"), onClick: () => runAction("verify") }
        ]
      });
      return {
        title: `Raspberry Pi 5 Deployment & Recovery${isEncrypted ? " (LUKS)" : ""}`,
        subtitle: "Interactive deployment and SSD recovery workflow for physical RPi 5 hardware.",
        cliScript: [rpiPlanCmd, rpiReproduceCmd, `nixberry verify ${name}`].join(" && \\\n"),
        steps
      };
    }

    // Scenario 3: Offline VM (standard or LUKS)
    if (isOffline) {
      const outDir = exportOutputDir.trim() || `/tmp/${name}-offline`;
      const steps = [];
      if (isEncrypted) {
        steps.push({
          id: "off-prepare",
          title: "Prepare encrypted image",
          detail: "Builds the LUKS disk locally and prompts for a passphrase in the terminal.",
          status: stepStatus(name, { actions: ["prepare-image-plan"], terminalModes: ["prepare-image"] }),
          actions: [
            { label: "Dry-run", onClick: () => runAction("prepare-image-plan") },
            { label: "Prepare image (terminal)", onClick: () => openTerminal(name, "prepare-image") }
          ]
        });
      }
      steps.push(
        {
          id: "off-export",
          title: "Export offline bundle",
          detail: "Builds disk/ISO, manifest, SHA256SUMS, and frozen recipe into a new directory.",
          status: stepStatus(name, { actions: ["export-apply"] }),
          inputs: [
            {
              type: "text",
              value: exportOutputDir,
              placeholder: `/tmp/${name}-offline`,
              ariaLabel: "Output directory for offline export",
              widthClass: "w-56",
              onChange: (v) => (exportOutputDir = v)
            }
          ],
          actions: [
            { label: "Export bundle…", primary: true, disabled: !opAvailable("export"), onClick: openExportGate }
          ]
        },
        {
          id: "off-verify",
          title: "Verify running offline VM",
          detail: "After importing and booting on the target host, verify live system state over SSH.",
          status: stepStatus(name, { actions: ["verify", "status"] }),
          actions: [
            { label: "Status", disabled: !opAvailable("status"), onClick: () => runAction("status") },
            { label: "Verify", disabled: !opAvailable("verify"), onClick: () => runAction("verify") }
          ]
        }
      );
      return {
        title: `Offline VM Export Workflow${isEncrypted ? " (LUKS)" : ""}`,
        subtitle: "Unmanaged hypervisor — prepare media locally and export a self-contained bundle.",
        cliScript: [
          ...(isEncrypted ? [`nixberry prepare-image ${name}`] : []),
          `nixberry export ${name} --output ${shellQuote(outDir)}`
        ].join(" && \\\n"),
        steps
      };
    }

    // Scenario 2: Managed VM — Encrypted (LUKS)
    if (isEncrypted) {
      return {
        title: `Encrypted VM Deployment (${selectedTarget.security?.mode?.toUpperCase()})`,
        subtitle: "Interactive LUKS steps run in the local 127.0.0.1 PTY terminal (passphrases are never logged).",
        cliScript: luksDeployScript,
        steps: [
          {
            id: "luks-prepare",
            title: "Prepare encrypted image",
            detail: "Builds the LUKS disk locally and prompts for a passphrase.",
            status: stepStatus(name, { terminalModes: ["prepare-image"] }),
            actions: [
              { label: "Dry-run", onClick: () => runAction("prepare-image-plan") },
              { label: "Prepare image (terminal)", onClick: () => openTerminal(name, "prepare-image") }
            ]
          },
          {
            id: "luks-plan",
            title: "Pre-flight hypervisor check",
            detail: "Verifies hypervisor storage, network, and prepared encryption.json.",
            status: stepStatus(name, { actions: ["plan"] }),
            actions: [
              { label: "Load plan", disabled: !opAvailable("plan"), onClick: () => runAction("plan") }
            ]
          },
          {
            id: "luks-reproduce",
            title: "Deploy VM (reproduce --apply)",
            detail: "Creates the VM, transfers/imports the encrypted disk, and boots it in the terminal.",
            status: stepStatus(name, { terminalModes: ["reproduce"] }),
            actions: [
              {
                label: "Deploy VM (terminal)",
                primary: true,
                disabled: !opAvailable("reproduce"),
                onClick: () => openTerminal(name, "reproduce")
              }
            ]
          },
          {
            id: "luks-unlock",
            title: "Unlock & finish (if waiting for passphrase)",
            detail: "Unlocks initrd (with optional manual IP) and finishes installation.",
            status: stepStatus(name, { terminalModes: ["unlock", "install"] }),
            inputs: [
              {
                type: "text",
                value: unlockAddressInput,
                placeholder: "IP address (optional)",
                ariaLabel: "IP address for unlock",
                widthClass: "w-44",
                onChange: (v) => (unlockAddressInput = v)
              }
            ],
            actions: [
              {
                label: "Unlock (terminal)",
                onClick: () => openTerminal(name, "unlock", { address: unlockAddressInput })
              },
              {
                label: "Install (terminal)",
                onClick: () => openTerminal(name, "install")
              }
            ]
          },
          {
            id: "luks-verify",
            title: "Verify live target",
            detail: "Confirms SSH identity and running system match the recipe.",
            status: stepStatus(name, { actions: ["verify"] }),
            actions: [
              { label: "Verify", disabled: !opAvailable("verify"), onClick: () => runAction("verify") }
            ]
          }
        ]
      };
    }

    // Scenario 1: Managed VM — Standard (unencrypted)
    return {
      title: `Managed VM Deployment (${platformLabel(selectedTarget)})`,
      subtitle: isAbsent
        ? "VM exists only as a declaration (state: absent) — follow these steps to deploy and verify."
        : "Pre-flight check, initial deployment, live verification, and diagnostics.",
      cliScript: [
        `nixberry plan ${name}`,
        `nixberry reproduce ${name} --apply`,
        `nixberry verify ${name}`,
        `nixberry doctor ${name}`
      ].join(" && \\\n"),
      steps: [
        {
          id: "vm-plan",
          title: "Pre-flight hypervisor check",
          detail: "Verifies storage, network, MAC addresses, and host reachability without writing.",
          status: stepStatus(name, { actions: ["plan"] }),
          actions: [
            { label: "Load plan", disabled: !opAvailable("plan"), onClick: () => runAction("plan") }
          ]
        },
        {
          id: "vm-reproduce",
          title: "Deploy VM (reproduce --apply)",
          detail: "Creates the VM, imports/installs the disk, boots it, and verifies disk boot.",
          status: stepStatus(name, { actions: ["reproduce-apply"] }),
          actions: [
            {
              label: "Deploy VM…",
              primary: isAbsent,
              disabled: !canWebDeploy,
              onClick: openReproduceGate
            }
          ]
        },
        {
          id: "vm-verify",
          title: "Verify live target",
          detail: "Confirms SSH identity and running system match the recipe.",
          status: stepStatus(name, { actions: ["verify"] }),
          actions: [
            { label: "Verify", disabled: !opAvailable("verify"), onClick: () => runAction("verify") }
          ]
        },
        {
          id: "vm-doctor",
          title: "Diagnostics check",
          detail: "Inspects identity, networking, services, and disks.",
          status: stepStatus(name, { actions: ["doctor"] }),
          actions: [
            {
              label: "Run doctor",
              disabled: !opAvailable("doctor"),
              onClick: () => { openDiagnostics("doctor"); }
            }
          ]
        }
      ]
    };
  });

  // Scenario 6: Clean Reset & Rebuild VM (when allowReset = true)
  let resetWorkflow = $derived.by(() => {
    if (!selectedName || !selectedTarget || !selectedTarget.allowReset || !opAvailable("reset")) return null;
    const name = selectedName;
    return {
      title: "Clean Reset & Rebuild VM",
      subtitle: "Safely shuts down and removes the VM disk while preserving machines/vm/ declaration, then redeploys.",
      cliScript: [
        `nixberry reset ${name}`,
        `nixberry reset ${name} --apply`,
        `nixberry reproduce ${name} --apply`
      ].join(" && \\\n"),
      steps: [
        {
          id: "rst-plan",
          title: "Reset pre-flight check",
          detail: "Verifies disk ownership, snapshots, and symlinks without shutting down or deleting.",
          status: stepStatus(name, { actions: ["reset-plan"] }),
          actions: [
            { label: "Load reset plan", onClick: () => runAction("reset-plan") }
          ]
        },
        {
          id: "rst-apply",
          title: "Reset VM (destructive)",
          detail: "Gracefully powers off and removes the VM and its owned disk (requires typing target name).",
          status: stepStatus(name, { actions: ["reset-apply"] }),
          actions: [
            { label: "Reset VM…", danger: true, onClick: openResetGate }
          ]
        },
        {
          id: "rst-redeploy",
          title: "Redeploy clean VM",
          detail: isEncrypted
            ? "Runs reproduce --apply interactively in the local PTY terminal."
            : "Runs pre-flight plan and reproduce --apply via confirmation gate.",
          status: stepStatus(name, { actions: ["reproduce-apply"], terminalModes: ["reproduce"] }),
          actions: [
            {
              label: isEncrypted ? "Redeploy (terminal)" : "Redeploy VM…",
              disabled: !opAvailable("reproduce"),
              onClick: () => (isEncrypted ? openTerminal(name, "reproduce") : openReproduceGate())
            }
          ]
        }
      ]
    };
  });
</script>

<div class="h-dvh grid grid-cols-[minmax(0,1fr)] grid-rows-[48px_1fr_auto] overflow-hidden" style="background: var(--bg); color: var(--text);">
  <!-- Topbar -->
  <header class="flex items-center justify-between max-sm:overflow-x-auto px-4 gap-3 border-b" style="background: var(--bg-elev); border-color: var(--border);">
    <div class="flex items-center gap-2.5 font-semibold min-w-0 max-sm:shrink-0 max-sm:min-w-max">
      <img src={nixberryLogo} alt="" class="w-7 h-7 shrink-0 object-contain" />
      <div class="flex items-center gap-2 font-bold text-[15px] shrink-0">
        <span>NixBerry <span class="hidden sm:inline">Mission Control</span></span>
        {#if versionBadge}
          <span class="pill accent mono" title={`NixBerry ${versionBadge}`}>{versionBadge}</span>
        {/if}
      </div>
      <div class="segmented shrink-0">
        <button
          class="btn {mainView === 'fleet' ? 'primary' : 'ghost'}"
          onclick={() => (mainView = "fleet")}
        >Fleet</button>
        <button
          class="btn {mainView === 'topology' ? 'primary' : 'ghost'}"
          onclick={() => (mainView = "topology")}
        >Topology</button>
      </div>
      {#if meta.recipe}
        <span class="pill mono truncate max-w-[300px] hidden xl:inline-flex" title={meta.recipe}>{meta.recipe}</span>
      {/if}
    </div>
    <div class="flex items-center gap-2 shrink-0">
      <button
        class="hidden md:inline-flex items-center justify-between gap-3 h-[30px] px-2.5 rounded-md border text-xs cursor-pointer min-w-[210px]"
        style="background: var(--bg); border-color: var(--border); color: var(--text-muted);"
        onclick={() => { paletteOpen = true; paletteQuery = ""; paletteIndex = 0; }}
      >
        <span>Quick command or target…</span>
        <kbd class="mono px-1.5 py-0.5 rounded border text-[11px]" style="background: var(--bg-panel); border-color: var(--border-strong);">Ctrl+K</kbd>
      </button>
      <button class="btn primary" onclick={() => (wizardOpen = true)}>+ New VM</button>
      <button class="btn" onclick={refreshFleetStatus}>Refresh status</button>
      <button
        class="btn ghost uppercase min-w-[30px]"
        onclick={toggleLang}
        title="Switch CLI language (NIXBERRY_LANG)"
        aria-label="Switch CLI language ({lang})"
      >{lang}</button>
      <button
        class="btn ghost min-w-[30px]"
        onclick={toggleTheme}
        title={themeMode === "system" ? `Theme: system (${systemTheme})` : `Theme: ${themeMode}`}
        aria-label={themeMode === "system" ? `Switch theme (currently system: ${systemTheme})` : `Switch theme (currently ${themeMode})`}
      >{themeMode === "system" ? "◐" : themeMode === "dark" ? "☾" : "☀"}</button>
    </div>
  </header>

  <!-- Workspace -->
  {#if mainView === "topology"}
    <TopologyView
      recipe={meta.recipe}
      hosts={topologyHosts}
      targets={targetsMap}
      {statusMap}
      selectedTargetName={selectedName}
      onOpenDetail={(name) => { mainView = "fleet"; selectTarget(name); }}
      onRunAction={(name, action) => runAction(action, { targetOverride: name })}
      onOpenTerminal={(name, mode) => openTerminal(name, mode)}
      onOpenWizard={() => (wizardOpen = true)}
    />
  {:else}
  <div class="grid grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)] sm:grid-rows-1 sm:grid-cols-[240px_minmax(0,1fr)] lg:grid-cols-[280px_minmax(0,1fr)] min-h-0 overflow-hidden">
    <label class="flex sm:hidden items-center gap-2 px-4 py-2 text-xs">
      Target
      <select class="field min-w-0 flex-1" value={selectedName || ""} onchange={(e) => selectTarget(e.currentTarget.value)}>
        {#each targetNames as name}
          <option value={name}>{name}</option>
        {/each}
      </select>
    </label>
    <!-- Fleet Sidebar -->
    <aside class="hidden sm:flex flex-col min-h-0 border-r" style="background: var(--bg-elev); border-color: var(--border);">
      <div class="p-3 border-b flex flex-col gap-2" style="border-color: var(--border);">
        <input
          bind:value={searchQuery}
          placeholder="Filter targets, platforms, configurations…"
          aria-label="Filter targets"
          class="field w-full"
        />
        <div class="flex gap-1.5 flex-wrap">
          <span class="pill">{targetNames.length} targets</span>
          <span class="pill green">{runningCount} running</span>
        </div>
      </div>

      <div class="flex-1 overflow-y-auto p-2">
        {#if loadingFleet}
          <div class="p-4 text-xs" style="color: var(--text-muted);">Loading declarations (`nixberry list --json`)…</div>
        {:else if fleetError}
          <div class="p-3 rounded-md text-xs" style="background: var(--red-soft); color: var(--red);">{fleetError}</div>
        {:else if filteredGroups.length === 0}
          <div class="p-4 text-xs text-center" style="color: var(--text-muted);">No declared targets.</div>
        {:else}
          {#each filteredGroups as [group, items]}
            <div class="flex items-center gap-1.5 text-[10.5px] uppercase tracking-wider font-semibold px-2 pt-2.5 pb-1" style="color: var(--text-dim);">
              <PlatformIcon platform={items[0].offline ? "offline" : items[0].backend} />
              <span style="text-box: trim-both cap alphabetic;">{group}</span>
            </div>
            {#each items as item}
              {@const st = statusMap[item.name]}
              <button
                class="w-full text-left rounded-lg px-2.5 py-2 mb-0.5 border cursor-pointer flex flex-col gap-1 transition-colors"
                style="background: {selectedName === item.name ? 'var(--bg-active)' : 'transparent'}; border-color: {selectedName === item.name ? 'var(--border-strong)' : 'transparent'};"
                onclick={() => selectTarget(item.name)}
              >
                <div class="flex items-center justify-between gap-2">
                  <span class="flex items-center gap-2 font-semibold text-[13px] truncate">
                    <span class="dot {statusDot(item.name)}"></span>
                    <span class="truncate">{item.name}</span>
                  </span>
                  <span class="pill {item.configuration === 'router' ? 'purple' : ''}" style="font-size: 10.5px; padding: 1px 6px;">
                    {item.configuration || "default"}
                  </span>
                </div>
                <div class="flex items-center justify-between text-[11.5px] pl-4" style="color: var(--text-muted);">
                  <span class="mono truncate">{st?.addresses?.[0] || st?.state || item.host || "—"}</span>
                  <span class="mono text-[10.5px]" style="color: var(--text-dim);">{item.backend}</span>
                </div>
              </button>
            {/each}
          {/each}
        {/if}
      </div>
    </aside>

    <!-- Main Panel -->
    <main class="flex flex-col min-h-0 overflow-hidden">
      {#if !selectedTarget}
        <div class="flex-1 grid place-items-center text-sm" style="color: var(--text-muted);">
          Select a target from the left panel.
        </div>
      {:else}
        <div class="px-5 pt-3.5 border-b" style="background: var(--bg-elev); border-color: var(--border);">
          <div class="flex items-start justify-between gap-4 flex-wrap mb-3">
            <div>
              <div class="flex items-center gap-2.5 flex-wrap">
                <h1 class="m-0 text-lg font-semibold tracking-tight">{selectedName}</h1>
                {#if selectedStatus?.state === "running"}
                  <span class="pill green">● running</span>
                {:else if selectedStatus?.state}
                  <span class="pill {selectedStatus.state === 'error' ? 'red' : ''}">○ {selectedStatus.state}</span>
                {:else}
                  <span class="pill">loading status…</span>
                {/if}
                <span class="pill accent">{selectedTarget.configuration || "default"}</span>
                {#if selectedTarget.rootFilesystem}
                  <span class="pill mono">{selectedTarget.rootFilesystem}</span>
                {/if}
                {#if selectedTarget.security?.mode && selectedTarget.security.mode !== "none"}
                  <span class="pill purple">{selectedTarget.security.mode.toUpperCase()}</span>
                {/if}
              </div>
              <div class="mono mt-1 text-xs" style="color: var(--text-muted);">
                {platformLabel(selectedTarget)} · host: {selectedTarget.host || "unmanaged"}
                {#if selectedTarget.deploymentMethod} · method: {selectedTarget.deploymentMethod}{/if}
                {#if selectedStatus?.addresses?.length} · {selectedStatus.addresses.join(", ")}{/if}
              </div>
            </div>

            <div class="flex items-center gap-2 flex-wrap">
              <button class="btn" disabled={!opAvailable("status")} onclick={() => runAction("status")}>Status</button>
              <button class="btn" disabled={!opAvailable("verify")} onclick={() => runAction("verify")}>Verify</button>
              <button class="btn" disabled={!opAvailable("probe")} onclick={() => runAction("probe")}>Probe</button>
              <button class="btn" disabled={!opAvailable("doctor")} onclick={() => { openDiagnostics("doctor"); }}>Doctor</button>
              <button class="btn" disabled={!opAvailable("ssh")} onclick={() => openTerminal(selectedName, "ssh")}>SSH</button>
              {#if isAbsent}
                <button class="btn" onclick={() => (activeTab = "deployment")}>Deployment guide</button>
              {/if}
            </div>
          </div>

          <nav class="flex gap-1 overflow-x-auto">
            {#each [
              ["overview", "Overview & Network"],
              ["updates", "Updates & Diff"],
              ["backups", "Backups & Snapshots"],
              ["diagnostics", "Diagnostics & Cleanup"],
              ["deployment", "Deployment & Plan"]
            ] as [id, label]}
              <button
                class="px-3 py-2 text-[12.8px] font-medium border-b-2 cursor-pointer flex items-center gap-1.5 bg-transparent border-x-0 border-t-0"
                style="color: {activeTab === id ? 'var(--text)' : 'var(--text-muted)'}; border-bottom-color: {activeTab === id ? 'var(--accent)' : 'transparent'};"
                onclick={() => (activeTab = id)}
              >
                <span>{label}</span>
                {#if id === "diagnostics" && doctorWarnCount > 0}
                  <span class="pill amber" style="padding: 0 5px; font-size: 10.5px;">{doctorWarnCount}</span>
                {/if}
              </button>
            {/each}
          </nav>
        </div>

        {#if panelOptions[activeTab]}
          <div class="px-5 pt-4 flex items-center justify-between flex-wrap gap-2">
            <div class="segmented" role="group" aria-label={`${activeTab} views`}>
              {#each panelOptions[activeTab] as [mode, label]}
                <button
                  class="btn {panelMode[activeTab] === mode ? 'primary' : 'ghost'}"
                  aria-pressed={panelMode[activeTab] === mode}
                  onclick={() => (panelMode[activeTab] = mode)}
                >{label}</button>
              {/each}
            </div>
          </div>
        {/if}

        <!-- Tab Content -->
        {#key panelMode[activeTab]}
        <div class="flex-1 overflow-y-auto p-5">
          {#if activeTab === "overview"}
            <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3 mb-4">
              <div class="card">
                <div class="text-xs mb-1.5" style="color: var(--text-muted);">State &amp; Address</div>
                <div class="text-base font-semibold">{selectedStatus?.state || "—"}</div>
                <div class="mono text-xs mt-1" style="color: var(--text-dim);">{selectedStatus?.addresses?.join(", ") || selectedStatus?.error || "—"}</div>
              </div>
              <div class="card">
                <div class="text-xs mb-1.5" style="color: var(--text-muted);">Configuration &amp; Profile</div>
                <div class="text-base font-semibold">{selectedTarget.configuration || "default"}</div>
                <div class="mono text-xs mt-1" style="color: var(--text-dim);">{selectedTarget.profile || "—"}</div>
              </div>
              <div class="card">
                <div class="text-xs mb-1.5" style="color: var(--text-muted);">Hardware / Resources</div>
                {#if selectedTarget.backend === "rpi"}
                  <div class="text-base font-semibold mono">{selectedTarget.spec?.hardwareSerial || "RPi 5"}</div>
                  <div class="mono text-xs mt-1 truncate" style="color: var(--text-dim);" title={selectedTarget.spec?.diskDevice}>{selectedTarget.spec?.diskDevice || "—"}</div>
                {:else}
                  <div class="text-base font-semibold">{selectedTarget.spec?.vcpus || "—"} vCPU · {selectedTarget.spec?.memoryMiB || "—"} MiB</div>
                  <div class="mono text-xs mt-1" style="color: var(--text-dim);">disk: {selectedTarget.spec?.diskGiB || "—"} GiB · fs: {selectedTarget.rootFilesystem || "ext4"}</div>
                {/if}
              </div>
              <div class="card">
                <div class="text-xs mb-1.5" style="color: var(--text-muted);">Security &amp; Reset</div>
                <div class="text-base font-semibold uppercase">{selectedTarget.security?.mode || "none"}</div>
                <div class="mono text-xs mt-1" style="color: var(--text-dim);">allowReset: {String(Boolean(selectedTarget.allowReset))}</div>
              </div>
            </div>

            <div class="grid grid-cols-1 xl:grid-cols-2 gap-3.5 mb-4">
              <div class="card min-w-0">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <span class="font-semibold text-xs">Network Interfaces (declared)</span>
                  <span class="mono text-xs" style="color: var(--text-dim);">nixberry show {selectedName} --json</span>
                </div>
                <div class="table-wrap">
                  <table>
                    <thead><tr><th>Interface</th><th>MAC</th><th>Mode</th><th>Address</th></tr></thead>
                    <tbody>
                      {#each extractInterfaces(selectedTarget) as nic}
                        <tr>
                          <td class="whitespace-nowrap"><strong>{nic.name}</strong> {#if nic.role}<span class="text-[11px]" style="color: var(--text-dim);">{nic.role}</span>{/if}</td>
                          <td class="mono whitespace-nowrap">{nic.mac}</td>
                          <td><span class="pill">{nic.mode}</span></td>
                          <td class="mono whitespace-nowrap">{nic.address}</td>
                        </tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
              </div>

              <div class="card min-w-0">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <div class="flex items-center gap-2">
                    <span class="font-semibold text-xs">Latest Result</span>
                    {#if targetData.verify || targetData.probe}
                      <div class="segmented sm">
                        <button
                          class="btn {effectiveOverviewCheck === 'verify' ? 'primary' : 'ghost'}"
                          disabled={!targetData.verify}
                          onclick={() => (overviewCheckTab = "verify")}
                        >Verify</button>
                        <button
                          class="btn {effectiveOverviewCheck === 'probe' ? 'primary' : 'ghost'}"
                          disabled={!targetData.probe}
                          onclick={() => (overviewCheckTab = "probe")}
                        >Probe</button>
                      </div>
                    {/if}
                  </div>
                  <div class="flex items-center gap-1.5">
                    <button class="btn sm" disabled={!opAvailable("verify")} onclick={() => runAction("verify")}>Verify</button>
                    <button class="btn sm" disabled={!opAvailable("probe")} onclick={() => runAction("probe")}>Probe</button>
                  </div>
                </div>
                {#if effectiveOverviewCheck === "probe" && targetData.probe}
                  <pre class="code-box max-h-56">{JSON.stringify(targetData.probe, null, 2)}</pre>
                {:else if targetData.verify}
                  <pre class="code-box max-h-56">{JSON.stringify(targetData.verify, null, 2)}</pre>
                {:else}
                  <div class="text-xs" style="color: var(--text-muted);">Click <strong>Verify</strong> or <strong>Probe</strong> to run a live check on this target.</div>
                {/if}
              </div>
            </div>

            {#if selectedTarget.operations?.length}
              <div class="card">
                <div class="font-semibold text-xs mb-2">Available operations for this target</div>
                <div class="flex gap-1.5 flex-wrap">
                  {#each selectedTarget.operations as op}
                    <span class="pill mono">{op}</span>
                  {/each}
                </div>
              </div>
            {/if}

          {:else if activeTab === "updates"}
            {@const action = panelMode.updates === "recipe" ? "diff" : "diffg"}
            {@const activeDiff = targetData[action]}
            {@const changes = activeDiff?.changes || []}
            {@const filteredChanges = diffFilter === "ALL" ? changes : changes.filter((c) => c.status.startsWith(diffFilter))}
            {@const pending = jobs.some((job) => job.target === selectedName && job.action === action && job.status === "running")}
            {#if action === "diff" && updateWorkflow}
              <details class="mb-3">
                <summary class="cursor-pointer text-xs select-none" style="color: var(--text-muted);">Update checklist and CLI commands</summary>
                <div class="mt-2">
                  <WorkflowChecklist {...updateWorkflow} onCopyCli={copyCli} />
                </div>
              </details>
            {/if}
            <div class="card">
              <div class="flex items-start justify-between flex-wrap gap-3">
                <div>
                  <h2 class="m-0 text-sm font-semibold">{action === "diff" ? "Changes before updating" : "Changes between installed generations"}</h2>
                  <p class="mt-1 mb-0 text-xs" style="color: var(--text-muted);">
                    {action === "diff"
                      ? "Compare the running system with the selected recipe."
                      : "Compare the two newest generations retained on this target."}
                  </p>
                </div>
                <div class="flex items-center gap-1.5 flex-wrap">
                  <button class="btn {action === 'diff' && activeDiff?.changed ? '' : 'primary'}" disabled={!opAvailable(action) || pending} onclick={() => runAction(action)}>
                    {pending ? "Comparing…" : activeDiff ? "Refresh comparison" : action === "diff" ? "Check for changes" : "Compare generations"}
                  </button>
                  {#if action === "diff"}
                    <button
                      class="btn {activeDiff?.changed ? 'primary' : ''}"
                      disabled={!opAvailable("update")}
                      title={`nixberry update ${selectedName} --apply`}
                      onclick={openUpdateGate}
                    >Update…</button>
                  {/if}
                </div>
              </div>

              {#if activeDiff}
                <div class="flex items-center gap-2 flex-wrap mt-4 mb-2">
                  <strong class="text-xs">{changes.length} package {changes.length === 1 ? "change" : "changes"}</strong>
                  {#if action === "diff" && typeof activeDiff.changed === "boolean"}
                    <span class="pill {activeDiff.changed ? 'accent' : 'green'}">{activeDiff.changed ? "Recipe differs" : "In sync"}</span>
                  {:else if action === "diffg"}
                    <span class="pill {activeDiff.activeIsNewer ? 'green' : 'amber'}">{activeDiff.activeIsNewer ? "Newer generation active" : "Newer generation inactive"}</span>
                  {/if}
                  {#if action === "diff" && activeDiff.closureSize}
                    <span class="pill mono">Closure delta: {formatDelta(activeDiff.closureSize.delta)}</span>
                  {/if}
                </div>
                <details class="text-xs mb-3">
                  <summary class="cursor-pointer" style="color: var(--text-muted);">Compared systems</summary>
                  <dl class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 mt-2 mono">
                    {#each (action === "diff" ? [["Running", activeDiff.runningSystem], ["Recipe", activeDiff.recipeSystem]] : [["Previous", activeDiff.previousGeneration], ["Newer", activeDiff.newerGeneration]]) as [label, value]}
                      <dt>{label}</dt><dd class="m-0 break-all">{value || "—"}</dd>
                    {/each}
                  </dl>
                </details>

                <div class="flex items-center justify-between flex-wrap gap-2 mb-2.5">
                  <div class="flex items-center flex-wrap gap-1.5">
                    {#each [["ALL", "All"], ["U", "Upgraded"], ["A", "Added"], ["R", "Removed"], ["D", "Downgraded"]] as [code, label]}
                      <button class="btn sm {diffFilter === code ? 'primary' : 'ghost'}" onclick={() => (diffFilter = code)}>{label}</button>
                    {/each}
                  </div>
                  <button class="btn sm ghost" onclick={() => (showRawDiff = !showRawDiff)}>{showRawDiff ? "Table" : "Raw nvd output"}</button>
                </div>

                {#if showRawDiff}
                  <pre class="code-box max-h-96">{activeDiff.output || "(empty output)"}</pre>
                {:else if filteredChanges.length}
                  <div class="table-wrap">
                    <table>
                      <thead><tr><th class="w-20">Type</th><th>Package</th><th>Version</th></tr></thead>
                      <tbody>
                        {#each filteredChanges as row}
                          <tr>
                            <td><span class="diff-badge {row.status[0]}">[{row.status}]</span></td>
                            <td class="mono font-semibold whitespace-nowrap">{row.name}</td>
                            <td class="mono break-words" style="color: var(--text-muted);">{row.versions}</td>
                          </tr>
                        {/each}
                      </tbody>
                    </table>
                  </div>
                {:else}
                  <div class="p-4 text-center text-xs" style="color: var(--text-muted);">
                    {activeDiff.changed === false
                      ? (action === "diff" ? "The running system matches the recipe exactly." : "No package changes between the compared generations.")
                      : "No items match the selected filter."}
                  </div>
                {/if}
              {/if}
            </div>

          {:else if activeTab === "backups"}
            {#if panelMode.backups === "restic"}
              <div class="card">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <span class="font-semibold text-xs">Restic backups &amp; freshness</span>
                  <div class="flex items-center gap-1.5 flex-wrap">
                    <button
                      class="btn"
                      disabled={!opAvailable("backup-check")}
                      title={backupCheckCliCmd()}
                      onclick={runBackupCheck}
                    >Check freshness</button>
                    <button
                      class="btn"
                      disabled={!opAvailable("backups") || (needsBackupAccess && !trimmedBackupAccess)}
                      title={needsBackupAccess && !trimmedBackupAccess ? "Restic backups requires --backup-access PRIVATE_CONTEXT_FILE" : backupsCliCmd()}
                      onclick={runBackups}
                    >List backups</button>
                    <button
                      class="btn primary"
                      disabled={!opAvailable("backup")}
                      onclick={openBackupGate}
                    >Back up…</button>
                  </div>
                </div>
                {#if needsBackupAccess}
                  <div class="mb-3 p-2.5 rounded-md border flex flex-col gap-2" style="background: var(--bg); border-color: var(--border);">
                    <div class="flex flex-col gap-1">
                      <label class="text-[11px] font-medium" style="color: var(--text-muted);" for="backup-access-input">
                        Private context for Restic (<code>--backup-access</code>)
                      </label>
                      <input
                        id="backup-access-input"
                        type="text"
                        class="field w-full mono"
                        style="background: var(--bg-panel); border-color: var(--border-strong);"
                        placeholder={`/home/user/.local/share/${selectedName || "target"}/access.json`}
                        value={currentBackupAccess}
                        oninput={(e) => setBackupAccess(e.currentTarget.value)}
                      />
                    </div>
                    <div class="flex items-center justify-between gap-2 flex-wrap">
                      <label class="inline-flex items-center gap-1.5 text-[11.5px] cursor-pointer" style="color: var(--text-muted);">
                        <input type="checkbox" bind:checked={independentBackupCheck} />
                        <span>Use <code>--backup-access</code> for <code>backup-check</code> too (no SSH to source)</span>
                      </label>
                      {#if useIndependentBackupCheck}
                        <label class="inline-flex items-center gap-1.5 text-[11.5px]" style="color: var(--text-muted);">
                          <code>--max-age-seconds</code>
                          <input
                            type="number"
                            min="1"
                            max="31536000"
                            class="field w-28 mono"
                            style="background: var(--bg-panel); border-color: var(--border-strong);"
                            bind:value={backupMaxAgeSeconds}
                          />
                        </label>
                      {/if}
                    </div>
                    <div class="text-[11px]" style="color: var(--text-muted);">
                      <code>backups</code> reads directly from storage (requires the path above). Unchecked <code>backup-check</code> checks over SSH on the server.
                    </div>
                  </div>
                {/if}
                {#if targetData["backup-check"]}
                  <pre class="code-box max-h-64 mb-3">{JSON.stringify(targetData["backup-check"], null, 2)}</pre>
                {/if}
                {#if targetData.backups?.snapshots?.length}
                  <div class="overflow-x-auto">
                    <table>
                      <thead><tr><th>Snapshot ID</th><th>Created</th><th>State</th></tr></thead>
                      <tbody>
                        {#each targetData.backups.snapshots as snap}
                          <tr>
                            <td class="mono whitespace-nowrap">{snap.snapshotId}</td>
                            <td class="mono whitespace-nowrap" style="color: var(--text-muted);">{formatTimestamp(snap.createdAt)}</td>
                            <td class="whitespace-nowrap"><span class="pill">{snap.state}</span></td>
                          </tr>
                        {/each}
                      </tbody>
                    </table>
                  </div>
                {:else if targetData.backups}
                  <pre class="code-box max-h-64">{JSON.stringify(targetData.backups, null, 2)}</pre>
                {:else}
                  <div class="text-xs" style="color: var(--text-muted);">
                    {#if needsBackupAccess && !trimmedBackupAccess}
                      Enter a <code>--backup-access</code> file path to list backups, or run <strong>Check freshness</strong> directly over SSH.
                    {:else}
                      Click <strong>Check freshness</strong> or <strong>List backups</strong>.
                    {/if}
                  </div>
                {/if}
              </div>

            {:else}
              <div class="card">
                <div class="flex items-center justify-between gap-2 flex-wrap mb-3">
                  <span class="font-semibold text-xs">Local Btrfs snapshots</span>
                  <div class="flex items-center gap-1.5">
                    <button class="btn" disabled={!opAvailable("snapshots")} title={`nixberry snapshots ${selectedName} --json`} onclick={() => runAction("snapshots")}>List snapshots</button>
                    <button class="btn primary" disabled={!opAvailable("snapshot")} onclick={openSnapshotGate}>Create snapshot…</button>
                  </div>
                </div>
                {#if targetData.snapshots}
                  <pre class="code-box max-h-80">{JSON.stringify(targetData.snapshots, null, 2)}</pre>
                {:else}
                  <div class="text-xs" style="color: var(--text-muted);">Click <strong>List snapshots</strong> to inspect local capture records.</div>
                {/if}
              </div>
            {/if}

          {:else if activeTab === "diagnostics" && panelMode.diagnostics === "doctor"}
            <div class="card">
              <div class="flex items-center justify-between mb-3">
                <span class="font-semibold text-xs">Diagnostics (nixberry doctor {selectedName} --json)</span>
                <button class="btn" disabled={!opAvailable("doctor")} onclick={() => runAction("doctor")}>Run doctor</button>
              </div>
              {#if doctorChecks.length}
                <div class="table-wrap">
                  <table>
                    <thead><tr><th class="w-32">Check</th><th class="w-24">Level</th><th>Detail</th></tr></thead>
                    <tbody>
                      {#each doctorChecks as check}
                        <tr>
                          <td class="mono font-semibold whitespace-nowrap">{check.name}</td>
                          <td><span class="pill {check.level === 'ok' ? 'green' : (check.level === 'warning' ? 'amber' : 'red')}">{check.level}</span></td>
                          <td class="break-words">
                            {check.message}
                            {#if check.hint}<div class="text-xs mt-0.5" style="color: var(--text-dim);">{check.hint}</div>{/if}
                          </td>
                        </tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
              {:else}
                <div class="text-xs" style="color: var(--text-muted);">Click <strong>Run doctor</strong> for a live check of identity, networking, services, and disks.</div>
              {/if}
            </div>

          {:else if activeTab === "diagnostics"}
            <div class="card">
              <div class="flex items-center justify-between mb-3">
                <span class="font-semibold text-xs">Cleanup preview (nixberry cleanup {selectedName} --json)</span>
                <button class="btn" disabled={!opAvailable("cleanup")} onclick={() => runAction("cleanup")}>Load cleanup</button>
              </div>
              {#if cleanupReport?.targets?.[selectedName]?.generations?.length}
                <div class="table-wrap">
                  <table>
                    <thead><tr><th>Generation</th><th>Created</th><th>Closure</th><th>Status</th><th>Protection</th></tr></thead>
                    <tbody>
                      {#each cleanupReport.targets[selectedName].generations as g}
                        <tr>
                          <td class="mono whitespace-nowrap">#{g.generation}</td>
                          <td class="mono whitespace-nowrap" style="color: var(--text-muted);">{formatTimestamp(g.timestamp)}</td>
                          <td class="mono whitespace-nowrap">{formatBytes(g.closureBytes)}</td>
                          <td><span class="pill {g.classification === 'protected' ? 'green' : 'amber'}">{g.classification}</span></td>
                          <td class="mono break-words" style="color: var(--text-muted);">{(g.protectedBy || []).join(", ") || "—"}</td>
                        </tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
              {:else if cleanupReport}
                <pre class="code-box max-h-72">{JSON.stringify(cleanupReport, null, 2)}</pre>
              {:else}
                <div class="text-xs" style="color: var(--text-muted);">Click <strong>Load cleanup</strong> (strictly read-only, deletes nothing).</div>
              {/if}
            </div>

          {:else if activeTab === "deployment"}
            {#if deploymentWorkflow}
              <WorkflowChecklist {...deploymentWorkflow} onCopyCli={copyCli} />
            {/if}

            {#if resetWorkflow}
              <WorkflowChecklist {...resetWorkflow} onCopyCli={copyCli} />
            {/if}

            <div class="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
              <div class="card">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <span class="font-semibold text-xs">Pre-flight plan output</span>
                  <button class="btn" disabled={!opAvailable("plan")} onclick={() => runAction("plan")}>Load plan</button>
                </div>
                {#if targetData.plan}
                  <pre class="code-box max-h-96">{JSON.stringify(targetData.plan, null, 2)}</pre>
                {:else}
                  <div class="text-xs" style="color: var(--text-muted);">Runs a read-only hypervisor / RPi verification without creating a VM or writing to disk.</div>
                {/if}
              </div>

              <div class="card">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <span class="font-semibold text-xs">Reset plan output</span>
                  <button class="btn" disabled={!opAvailable("reset") || !selectedTarget.allowReset} onclick={() => runAction("reset-plan")}>Load reset plan</button>
                </div>
                {#if !selectedTarget.allowReset}
                  <div class="text-xs" style="color: var(--text-muted);">Removal is not allowed (<code>allowReset = false</code>).</div>
                {:else if targetData["reset-plan"]}
                  <pre class="code-box max-h-96">{JSON.stringify(targetData["reset-plan"], null, 2)}</pre>
                {:else}
                  <div class="text-xs" style="color: var(--text-muted);">Verifies disks, snapshots, and symlinks without shutting down or deleting anything.</div>
                {/if}
              </div>

              {#if !selectedTarget.offline && opAvailable("export")}
                <div class="card xl:col-span-2">
                  <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                    <span class="font-semibold text-xs">Offline bundle export</span>
                    <button class="btn" disabled={!opAvailable("export")} onclick={openExportGate}>Export bundle…</button>
                  </div>
                  <div class="flex flex-col sm:flex-row gap-2 items-stretch sm:items-center">
                    <input
                      bind:value={exportOutputDir}
                      placeholder={`/tmp/${selectedName}-offline`}
                      aria-label="Output directory for offline export"
                      class="field flex-1 mono"
                    />
                    <span class="text-xs" style="color: var(--text-dim);">New output directory outside the recipe (<code>--output</code>).</span>
                  </div>
                </div>
              {/if}
            </div>
          {/if}
        </div>
        {/key}
      {/if}
    </main>
  </div>
  {/if}

  <!-- Bottom Command & Log Drawer + Embedded Terminal -->
  <section
    class="relative border-t flex flex-col {drawerResizing ? '' : 'transition-all'}"
    style="background: var(--bg-elev); border-color: var(--border); height: {drawerOpen ? `${drawerHeight}px` : '36px'};"
  >
    <div
      class="absolute -top-1 left-0 right-0 h-2 cursor-ns-resize z-20 group"
      role="separator"
      aria-orientation="horizontal"
      aria-label="Resize drawer height"
      onpointerdown={startDrawerResize}
    >
      <div
        class="h-0.5 mt-1 w-full transition-colors"
        style="background: {drawerResizing ? 'var(--accent)' : 'transparent'};"
      ></div>
    </div>
    <div
      class="h-9 min-h-[36px] px-3.5 flex items-center justify-between border-b cursor-pointer select-none gap-2"
      style="border-color: var(--border);"
      role="button"
      tabindex="0"
      onclick={() => { drawerOpen = !drawerOpen; if (drawerOpen && drawerMode === "logs") drawerAutoFollow = true; }}
      onkeydown={(e) => { if (e.key === "Enter" || e.key === " ") { drawerOpen = !drawerOpen; if (drawerOpen && drawerMode === "logs") drawerAutoFollow = true; } }}
    >
      <div class="flex items-center gap-2.5 min-w-0">
        <div
          class="segmented sm shrink-0"
          role="presentation"
          onclick={(e) => e.stopPropagation()}
        >
          <button
            class="btn {drawerMode === 'logs' ? 'primary' : 'ghost'}"
            onclick={() => { drawerMode = "logs"; drawerOpen = true; drawerAutoFollow = true; }}
          >Logs</button>
          <button
            class="btn {drawerMode === 'terminal' ? 'primary' : 'ghost'}"
            onclick={() => { drawerMode = "terminal"; drawerOpen = true; if (drawerHeight < 320) drawerHeight = 320; }}
          >
            Terminal{#if runningTerminalCount > 0} ({runningTerminalCount}){/if}
          </button>
        </div>
        {#if drawerCommand}
          <button
            type="button"
            class="mono text-xs truncate text-left bg-transparent border-0 rounded px-1.5 py-0.5 -mx-1.5 cursor-pointer transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text)]"
            style="color: var(--text-muted);"
            title={`Click to copy: ${drawerCommand}`}
            aria-label="Copy command to clipboard"
            onclick={(e) => { e.stopPropagation(); copyCli(drawerCommand); }}
            onkeydown={(e) => { e.stopPropagation(); }}
          >
            {drawerCommand}
          </button>
        {:else}
          <span class="mono text-xs truncate" style="color: var(--text-muted);">
            {drawerMode === "terminal" ? "Local PTY terminal" : "—"}
          </span>
        {/if}
      </div>
      <div class="flex items-center gap-2 shrink-0">
        {#if drawerMode === "terminal"}
          <span class="pill {runningTerminalCount > 0 ? 'green' : ''}">
            {runningTerminalCount > 0 ? `${runningTerminalCount} active` : "idle"}
          </span>
        {:else}
          <span class="pill {activeJob?.status === 'running' ? 'accent' : (activeJob?.status === 'error' ? 'red' : 'green')}">
            {activeJob?.status || "idle"}
          </span>
        {/if}
        <span style="color: var(--text-muted);">{drawerOpen ? "▼" : "▲"}</span>
      </div>
    </div>

    <div class="flex-1 min-h-0 overflow-hidden" style="display: {drawerOpen ? 'flex' : 'none'};">
      <div class="flex-1 grid grid-cols-[220px_1fr] lg:grid-cols-[260px_1fr] min-h-0 overflow-hidden" style="display: {drawerMode === 'logs' ? 'grid' : 'none'};">
        <div class="border-r overflow-y-auto p-1.5" style="border-color: var(--border);">
          {#each jobs as job}
            <button
              class="w-full text-left rounded-md px-2 py-1.5 mb-0.5 border cursor-pointer flex flex-col gap-0.5"
              style="background: {activeJob?.id === job.id ? 'var(--bg-active)' : 'transparent'}; border-color: {activeJob?.id === job.id ? 'var(--border-strong)' : 'transparent'};"
              onclick={() => { selectedJobId = job.id; drawerAutoFollow = true; }}
            >
              <span class="mono text-[11.5px] truncate">{job.cmd}</span>
              <div class="flex justify-between text-[10.5px]" style="color: var(--text-dim);">
                <span>{job.id}</span>
                <span style="color: {job.status === 'running' ? 'var(--accent-text)' : (job.status === 'error' ? 'var(--red)' : 'var(--green)')};">
                  {job.status}{job.exitCode !== null && job.exitCode !== undefined ? ` (${job.exitCode})` : ""}
                </span>
              </div>
            </button>
          {/each}
        </div>

        <div class="flex flex-col min-h-0">
          <div class="flex items-center justify-between px-3 py-1.5 border-b gap-2" style="border-color: var(--border);">
            <div class="flex items-center gap-1.5">
              <button class="btn sm {drawerView === 'stderr' ? 'primary' : 'ghost'}" onclick={() => { drawerView = "stderr"; drawerAutoFollow = true; }}>stderr (progress)</button>
              <button class="btn sm {drawerView === 'stdout' ? 'primary' : 'ghost'}" onclick={() => { drawerView = "stdout"; drawerAutoFollow = true; }}>stdout (JSON)</button>
            </div>
            <div class="flex items-center gap-1.5">
              {#if !drawerAutoFollow}
                <button
                  class="btn sm ghost"
                  onclick={() => { drawerAutoFollow = true; if (drawerLogEl) drawerLogEl.scrollTop = drawerLogEl.scrollHeight; }}
                >↓ Jump to end</button>
              {/if}
              <button class="btn sm ghost" disabled={!jobs.some((j) => j.status !== "running")} onclick={clearFinishedJobs}>Clear finished</button>
              <button class="btn sm" disabled={!activeJob} onclick={() => copyCli(activeJob?.cmd)}>Copy CLI</button>
            </div>
          </div>
          {#if activeJob?.error}
            <div class="px-3 py-1.5 text-xs border-b" style="background: var(--red-soft); color: var(--red); border-color: var(--border);">
              {activeJob.error}
            </div>
          {/if}
          <pre
            bind:this={drawerLogEl}
            onscroll={onDrawerLogScroll}
            class="flex-1 overflow-y-auto m-0 p-3 mono text-[11.8px] whitespace-pre-wrap"
            style="background: var(--bg);"
          >{drawerView === "stderr" ? (activeJob?.stderr || "") : (activeJob?.stdout || "")}</pre>
        </div>
      </div>

      <div class="flex-1 min-h-0 overflow-hidden" style="display: {drawerMode === 'terminal' ? 'flex' : 'none'};">
        <TerminalDrawer
          sessions={terminalSessions}
          activeSessionId={activeTerminalId}
          {theme}
          visible={drawerOpen && drawerMode === "terminal"}
          onSelectSession={(id) => (activeTerminalId = id)}
          onCloseSession={handleCloseTerminal}
          onSessionUpdate={upsertTerminalSession}
          onCopyCli={copyCli}
        />
      </div>
    </div>
  </section>
</div>

<!-- Command Palette -->
{#if paletteOpen}
  <div
    class="fixed inset-0 z-50 flex items-center justify-center p-5"
    style="background: rgba(5, 8, 14, 0.68); backdrop-filter: blur(3px);"
    role="dialog"
    aria-modal="true"
    aria-label="Command palette"
    tabindex="-1"
    onclick={(e) => { if (e.target === e.currentTarget) paletteOpen = false; }}
    onkeydown={(e) => { if (e.key === "Escape") paletteOpen = false; }}
  >
    <div class="w-full max-w-[560px] rounded-xl border overflow-hidden shadow-2xl" style="background: var(--bg-elev); border-color: var(--border-strong);">
      <div class="px-3.5 py-2.5 border-b flex items-center gap-2" style="border-color: var(--border);">
        <input
          bind:this={paletteInput}
          bind:value={paletteQuery}
          placeholder="Type an action or target (doctor, diff, verify, broucek…)"
          aria-label="Search actions or targets"
          class="flex-1 bg-transparent border-none text-sm"
          style="color: var(--text);"
        />
        <kbd class="mono px-1.5 py-0.5 rounded border text-[11px]" style="background: var(--bg-panel); border-color: var(--border-strong); color: var(--text-muted);">Esc</kbd>
      </div>
      <div class="max-h-80 overflow-y-auto p-2">
        {#each paletteItems as item, idx}
          <button
            class="w-full text-left px-2.5 py-2 rounded-md border-none cursor-pointer flex items-center justify-between gap-3"
            style="background: {idx === paletteIndex ? 'var(--bg-active)' : 'transparent'}; color: var(--text);"
            onclick={() => { paletteOpen = false; item.run(); }}
          >
            <span class="text-xs font-medium">{item.title}</span>
            <span class="mono text-[11px] truncate" style="color: var(--text-dim);">{item.cmd}</span>
          </button>
        {:else}
          <div class="p-3 text-xs" style="color: var(--text-muted);">Nothing found.</div>
        {/each}
      </div>
    </div>
  </div>
{/if}

<GateModal
  open={gate.open}
  title={gate.title}
  cliCommand={gate.cliCommand}
  targetName={gate.targetName}
  planData={gate.planData}
  planLoading={gate.planLoading}
  planError={gate.planError}
  destructive={gate.destructive}
  checklist={gate.checklist}
  confirmLabel={gate.confirmLabel}
  onClose={() => { gateSeq++; gate = { ...gate, open: false, planJobId: null }; }}
  onCopyCli={copyCli}
  onConfirm={confirmGate}
/>

<NewVmWizard
  open={wizardOpen}
  {lang}
  onClose={() => (wizardOpen = false)}
  onCopyCli={copyCli}
  onCreated={handleVmCreated}
/>

{#if toastText}
  <div class="fixed right-4 bottom-12 z-50 px-3 py-2 rounded-lg border text-xs shadow-xl" style="background: var(--bg-panel); border-color: var(--border-strong);">
    {toastText}
  </div>
{/if}

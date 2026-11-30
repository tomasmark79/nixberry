<script>
  import { onMount } from "svelte";
  import { apiJson, closeTerminal, streamJob } from "./lib/api.js";
  import GateModal from "./lib/GateModal.svelte";
  import NewVmWizard from "./lib/NewVmWizard.svelte";
  import TerminalDrawer from "./lib/TerminalDrawer.svelte";
  import TopologyView from "./lib/TopologyView.svelte";
  import {
    extractInterfaces,
    formatBytes,
    formatDelta,
    formatUtc,
    groupLabel,
    platformLabel
  } from "./lib/format.js";

  let meta = $state({ recipe: "", version: "", phase: 3, readOnly: false });
  let mainView = $state("fleet"); // "fleet" | "topology"
  let topologyHosts = $state({});
  let targetsMap = $state({});
  let statusMap = $state({});
  let selectedName = $state(null);
  let targetDetail = $state(null);
  let searchQuery = $state("");
  let activeTab = $state("overview");
  const THEME_STORAGE_KEY = "nixberry_ui_theme_mode";
  let lang = $state("cs");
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
  let diffMode = $state("recipe");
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
    confirmLabel: "Spustit --apply",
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
    showToast(`Zkopírováno: ${cmd}`);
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
    if (idx === -1) {
      terminalSessions = [patch, ...terminalSessions];
    } else {
      const next = [...terminalSessions];
      next[idx] = { ...next[idx], ...patch };
      terminalSessions = next;
    }
  }

  async function openTerminal(target, mode = "ssh", { address = "" } = {}) {
    if (!target) return;
    try {
      const body = { mode };
      if (address.trim()) {
        body.address = address.trim();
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
      showToast(`Terminál (${mode}) selhal: ${err.message}`);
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
      showToast(`Chyba načtení ${name}: ${err.message}`);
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
      showToast(`Status selhal: ${err.message}`);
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
      showToast("Zadej cestu k --backup-access souboru (Restic nekontaktuje zdroj).");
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
        showToast("Zadej platný limit stáří v sekundách (1–31536000).");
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
        },
        onError: (err) => {
          upsertJob({ id: summary.id, status: "error", error: err.message });
        }
      });
    } catch (err) {
      showToast(`Akce ${action} selhala: ${err.message}`);
    }
  }

  async function selectTarget(name) {
    selectedName = name;
    targetDetail = null;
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
    const label = themeMode === "system" ? `systém (${systemTheme === "dark" ? "tmavý" : "světlý"})` : themeMode === "dark" ? "tmavý" : "světlý";
    showToast(`Motiv: ${label}`);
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
        { title: `Otevřít SSH terminál (${selectedName})`, cmd: `nixberry ssh ${selectedName}`, run: () => openTerminal(selectedName, "ssh") },
        { title: `Doctor diagnostika (${selectedName})`, cmd: `nixberry doctor ${selectedName} --json`, run: () => { mainView = "fleet"; activeTab = "diagnostics"; runAction("doctor"); } },
        { title: `Verify proti receptu (${selectedName})`, cmd: `nixberry verify ${selectedName} --json`, run: () => runAction("verify") },
        { title: `Diff proti receptu (${selectedName})`, cmd: `nixberry diff ${selectedName} --json`, run: () => { mainView = "fleet"; activeTab = "updates"; diffMode = "recipe"; runAction("diff"); } },
        { title: `Diff generací (${selectedName})`, cmd: `nixberry diffg ${selectedName} --json`, run: () => { mainView = "fleet"; activeTab = "updates"; diffMode = "generations"; runAction("diffg"); } },
        { title: `Update plán (${selectedName})`, cmd: `nixberry update ${selectedName} --json`, run: () => { mainView = "fleet"; activeTab = "updates"; runAction("update-plan"); } },
        { title: `Probe (${selectedName})`, cmd: `nixberry probe ${selectedName} --json`, run: () => runAction("probe") },
        { title: `Cleanup náhled (${selectedName})`, cmd: `nixberry cleanup ${selectedName} --json`, run: () => { mainView = "fleet"; activeTab = "diagnostics"; runAction("cleanup"); } },
        { title: `Backup freshness (${selectedName})`, cmd: backupCheckCliCmd(), run: () => { mainView = "fleet"; activeTab = "backups"; runBackupCheck(); } }
      );
    }
    base.push(
      { title: "Přepnout na Topologii infrastruktury", cmd: "GET /api/topology", run: () => (mainView = "topology") },
      { title: "Přepnout na přehled Flotily", cmd: "Flotila", run: () => (mainView = "fleet") },
      { title: "Obnovit stav celé flotily", cmd: "nixberry status --json", run: () => refreshFleetStatus() }
    );
    for (const name of targetNames) {
      const t = targetsMap[name];
      base.push({
        title: `Přepnout na cíl: ${name}`,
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

  async function openGate({ title, cliCommand, planAction, applyAction, extraBody = {}, destructive = false, confirmLabel = "Spustit --apply", checklist = [] }) {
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
            gate = { ...gate, planJobId: null, planLoading: false, planError: detail.error || detail.stderr || "Plán selhal." };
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
      title: `Aktualizace systému: ${selectedName}`,
      cliCommand: `nixberry update ${selectedName} --apply --json`,
      planAction: "update-plan",
      applyAction: "update-apply",
      confirmLabel: "Spustit update --apply",
      checklist: [
        { tone: "ok", title: "Dvoufázový přenos a ověření", detail: "CLI před aktivací ověří identitu, zámky a generaci na cíli." },
        { tone: "info", title: "Bez automatického rebootu", detail: "Po aktivaci CLI oznámí, zda je potřeba ruční restart (rebootRequired)." },
        { tone: "ok", title: "Živý průběh v Draweru", detail: "Celý stderr log poběží přes SSE v Command & Log Draweru." }
      ]
    });
  }

  function openBackupGate() {
    if (!selectedName) return;
    openGate({
      title: `Šifrovaná záloha: ${selectedName}`,
      cliCommand: `nixberry backup ${selectedName} --apply --json`,
      planAction: "backup-plan",
      applyAction: "backup-apply",
      confirmLabel: "Spustit backup --apply",
      checklist: [
        { tone: "ok", title: "Ověření zdrojové generace", detail: "Záloha vyžaduje shodu běžící generace a politiky s receptem." },
        { tone: "info", title: "Žádná tajemství v prohlížeči", detail: "Přístupové klíče zůstávají na serveru nebo v privátním kontextu." }
      ]
    });
  }

  function openSnapshotGate() {
    if (!selectedName) return;
    openGate({
      title: `Lokální Btrfs snapshot: ${selectedName}`,
      cliCommand: `nixberry snapshot ${selectedName} --apply --json`,
      planAction: "snapshot-plan",
      applyAction: "snapshot-apply",
      confirmLabel: "Spustit snapshot --apply",
      checklist: [
        { tone: "warn", title: "Krátké pozastavení deklarovaných writerů", detail: "CLI dočasně pozastaví deklarované služby během zachycení Btrfs subvolumu." },
        { tone: "ok", title: "Dočasný stav na zdrojovém disku", detail: "Lokální snapshot nenahrazuje vzdálenou šifrovanou zálohu." }
      ]
    });
  }

  function openExportGate() {
    if (!selectedName) return;
    const outDir = exportOutputDir.trim() || `/tmp/${selectedName}-offline`;
    exportOutputDir = outDir;
    openGate({
      title: `Offline export balíčku: ${selectedName}`,
      cliCommand: `nixberry export ${selectedName} --output ${outDir} --json`,
      planAction: "export-plan",
      applyAction: "export-apply",
      extraBody: { output: outDir },
      confirmLabel: "Spustit export",
      checklist: [
        { tone: "ok", title: "Nový adresář mimo recept", detail: `Výstup: ${outDir} (existující adresář CLI bezpečně odmítne).` },
        { tone: "info", title: "Nevyžaduje připojení k hypervizoru", detail: "Sestaví médium, manifest, SHA256SUMS a zmrazený recept." }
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
      confirmLabel: "Potvrdit reset --apply",
      checklist: [
        { tone: "warn", title: "Korektní vypnutí a odstranění disku", detail: "Nikdy neeskaluje na nucené vypnutí ani nemaže sdílené disky." },
        { tone: "ok", title: "Deklarace zůstane zachována", detail: `Soubor machines/vm/${selectedName}.nix se nemaže.` }
      ]
    });
  }

  function openReproduceGate() {
    if (!selectedName) return;
    openGate({
      title: `První nasazení VM: ${selectedName}`,
      cliCommand: `nixberry reproduce ${selectedName} --apply`,
      planAction: "plan",
      applyAction: "reproduce-apply",
      confirmLabel: "Spustit reproduce --apply",
      checklist: [
        { tone: "ok", title: "Pre-flight kontrola hypervizoru", detail: "Ověří úložiště, síť, MAC adresy a že VM ještě neexistuje." },
        { tone: "info", title: "Vytvoření, import/instalace a ověření bootu", detail: "CLI vytvoří VM podle metody (image/iso), spustí ji a ověří boot z disku." },
        { tone: "ok", title: "Živý log v Draweru", detail: "Operace běží neinteraktivně a celý průběh uvidíš v Command & Log Draweru." }
      ]
    });
  }

  async function handleVmCreated(result, cliCommand, stderrText = "") {
    wizardOpen = false;
    showToast(`Deklarace vytvořena: ${result?.target || ""}`);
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
</script>

<div class="h-screen grid grid-rows-[48px_1fr_auto] overflow-hidden" style="background: var(--bg); color: var(--text);">
  <!-- Topbar -->
  <header class="flex items-center justify-between px-4 gap-3 border-b" style="background: var(--bg-elev); border-color: var(--border);">
    <div class="flex items-center gap-2.5 font-semibold min-w-0">
      <div class="w-6 h-6 rounded-md grid place-items-center text-white mono font-bold shrink-0" style="background: linear-gradient(135deg, #5b8cff, #a78bfa);">NB</div>
      <span>NixBerry</span>
      <span class="pill accent mono hidden lg:inline-flex">Phase 3 · Mission Control</span>
      <div class="segmented shrink-0">
        <button
          class="btn {mainView === 'fleet' ? 'primary' : 'ghost'}"
          onclick={() => (mainView = "fleet")}
        >Flotila</button>
        <button
          class="btn {mainView === 'topology' ? 'primary' : 'ghost'}"
          onclick={() => (mainView = "topology")}
        >Topologie</button>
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
        <span>Rychlý příkaz nebo cíl…</span>
        <kbd class="mono px-1.5 py-0.5 rounded border text-[11px]" style="background: var(--bg-panel); border-color: var(--border-strong);">Ctrl+K</kbd>
      </button>
      <button class="btn primary" onclick={() => (wizardOpen = true)}>+ Nový VM</button>
      <button class="btn" onclick={refreshFleetStatus}>Obnovit stav</button>
      <button
        class="btn ghost uppercase min-w-[30px]"
        onclick={toggleLang}
        title="Přepnout jazyk CLI (NIXBERRY_LANG)"
        aria-label="Přepnout jazyk CLI ({lang})"
      >{lang}</button>
      <button
        class="btn ghost min-w-[30px]"
        onclick={toggleTheme}
        title={themeMode === "system" ? `Motiv: systém (${systemTheme === "dark" ? "tmavý" : "světlý"})` : themeMode === "dark" ? "Motiv: tmavý" : "Motiv: světlý"}
        aria-label={themeMode === "system" ? `Přepnout motiv (aktuálně systém: ${systemTheme === "dark" ? "tmavý" : "světlý"})` : themeMode === "dark" ? "Přepnout motiv (aktuálně tmavý)" : "Přepnout motiv (aktuálně světlý)"}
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
  <div class="grid grid-cols-[240px_1fr] lg:grid-cols-[280px_1fr] min-h-0 overflow-hidden">
    <!-- Fleet Sidebar -->
    <aside class="flex flex-col min-h-0 border-r" style="background: var(--bg-elev); border-color: var(--border);">
      <div class="p-3 border-b flex flex-col gap-2" style="border-color: var(--border);">
        <input
          bind:value={searchQuery}
          placeholder="Filtrovat cíle, platformy, konfigurace…"
          aria-label="Filtrovat cíle"
          class="field w-full"
        />
        <div class="flex gap-1.5 flex-wrap">
          <span class="pill">{targetNames.length} cílů</span>
          <span class="pill green">{runningCount} běží</span>
        </div>
      </div>

      <div class="flex-1 overflow-y-auto p-2">
        {#if loadingFleet}
          <div class="p-4 text-xs" style="color: var(--text-muted);">Načítám deklarace (`nixberry list --json`)…</div>
        {:else if fleetError}
          <div class="p-3 rounded-md text-xs" style="background: var(--red-soft); color: var(--red);">{fleetError}</div>
        {:else if filteredGroups.length === 0}
          <div class="p-4 text-xs text-center" style="color: var(--text-muted);">Žádné deklarované cíle.</div>
        {:else}
          {#each filteredGroups as [group, items]}
            <div class="text-[10.5px] uppercase tracking-wider font-semibold px-2 pt-2.5 pb-1" style="color: var(--text-dim);">
              {group}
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
          Vyber cíl v levém panelu.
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
                  <span class="pill">stav se načítá…</span>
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
              <button class="btn" disabled={!opAvailable("doctor")} onclick={() => { activeTab = "diagnostics"; runAction("doctor"); }}>Doctor</button>
              <button class="btn" disabled={!opAvailable("ssh")} onclick={() => openTerminal(selectedName, "ssh")}>SSH</button>
              {#if isAbsent}
                <button class="btn" onclick={() => (activeTab = "deployment")}>Postup nasazení</button>
              {/if}
            </div>
          </div>

          <nav class="flex gap-1 overflow-x-auto">
            {#each [
              ["overview", "Přehled & Síť"],
              ["updates", "Aktualizace & Diff"],
              ["backups", "Zálohy & Snapshoty"],
              ["diagnostics", "Diagnostika & Úklid"],
              ["deployment", "Nasazení & Plán"]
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

        <!-- Tab Content -->
        <div class="flex-1 overflow-y-auto p-5">
          {#if activeTab === "overview"}
            <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3 mb-4">
              <div class="card">
                <div class="text-xs mb-1.5" style="color: var(--text-muted);">Stav &amp; Adresa</div>
                <div class="text-base font-semibold">{selectedStatus?.state || "—"}</div>
                <div class="mono text-xs mt-1" style="color: var(--text-dim);">{selectedStatus?.addresses?.join(", ") || selectedStatus?.error || "—"}</div>
              </div>
              <div class="card">
                <div class="text-xs mb-1.5" style="color: var(--text-muted);">Konfigurace &amp; Profil</div>
                <div class="text-base font-semibold">{selectedTarget.configuration || "default"}</div>
                <div class="mono text-xs mt-1" style="color: var(--text-dim);">{selectedTarget.profile || "—"}</div>
              </div>
              <div class="card">
                <div class="text-xs mb-1.5" style="color: var(--text-muted);">Hardware / Zdroje</div>
                {#if selectedTarget.backend === "rpi"}
                  <div class="text-base font-semibold mono">{selectedTarget.spec?.hardwareSerial || "RPi 5"}</div>
                  <div class="mono text-xs mt-1 truncate" style="color: var(--text-dim);" title={selectedTarget.spec?.diskDevice}>{selectedTarget.spec?.diskDevice || "—"}</div>
                {:else}
                  <div class="text-base font-semibold">{selectedTarget.spec?.vcpus || "—"} vCPU · {selectedTarget.spec?.memoryMiB || "—"} MiB</div>
                  <div class="mono text-xs mt-1" style="color: var(--text-dim);">disk: {selectedTarget.spec?.diskGiB || "—"} GiB · fs: {selectedTarget.rootFilesystem || "ext4"}</div>
                {/if}
              </div>
              <div class="card">
                <div class="text-xs mb-1.5" style="color: var(--text-muted);">Bezpečnost &amp; Reset</div>
                <div class="text-base font-semibold uppercase">{selectedTarget.security?.mode || "none"}</div>
                <div class="mono text-xs mt-1" style="color: var(--text-dim);">allowReset: {String(Boolean(selectedTarget.allowReset))}</div>
              </div>
            </div>

            <div class="grid grid-cols-1 xl:grid-cols-2 gap-3.5 mb-4">
              <div class="card min-w-0">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <span class="font-semibold text-xs">Síťová rozhraní (deklarace)</span>
                  <span class="mono text-xs" style="color: var(--text-dim);">nixberry show {selectedName} --json</span>
                </div>
                <div class="table-wrap">
                  <table>
                    <thead><tr><th>Rozhraní</th><th>MAC</th><th>Režim</th><th>Adresa</th></tr></thead>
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
                    <span class="font-semibold text-xs">Poslední výsledek</span>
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
                  <div class="text-xs" style="color: var(--text-muted);">Klikni na <strong>Verify</strong> nebo <strong>Probe</strong> pro živé ověření cíle.</div>
                {/if}
              </div>
            </div>

            {#if selectedTarget.operations?.length}
              <div class="card">
                <div class="font-semibold text-xs mb-2">Dostupné operace pro tento cíl</div>
                <div class="flex gap-1.5 flex-wrap">
                  {#each selectedTarget.operations as op}
                    <span class="pill mono">{op}</span>
                  {/each}
                </div>
              </div>
            {/if}

          {:else if activeTab === "updates"}
            {@const activeDiff = diffMode === "recipe" ? targetData.diff : targetData.diffg}
            {@const changes = activeDiff?.changes || []}
            {@const filteredChanges = diffFilter === "ALL" ? changes : changes.filter((c) => c.status.startsWith(diffFilter))}
            <div class="card mb-4">
              <div class="flex items-center justify-between flex-wrap gap-2 mb-3">
                <div class="flex items-center gap-2 flex-wrap">
                  <div class="segmented">
                    <button
                      class="btn {diffMode === 'recipe' ? 'primary' : 'ghost'}"
                      onclick={() => (diffMode = "recipe")}
                    >Recept vs. běžící (diff)</button>
                    <button
                      class="btn {diffMode === 'generations' ? 'primary' : 'ghost'}"
                      onclick={() => (diffMode = "generations")}
                    >Generace (diffg)</button>
                  </div>
                  <button class="btn" disabled={!opAvailable(diffMode === "recipe" ? "diff" : "diffg")} onclick={() => runAction(diffMode === "recipe" ? "diff" : "diffg")}>
                    Spustit {diffMode === "recipe" ? "diff" : "diffg"}
                  </button>
                </div>
                <div class="flex items-center gap-2">
                  {#if diffMode === "recipe" && activeDiff?.closureSize}
                    <span class="pill mono">Closure delta: {formatDelta(activeDiff.closureSize.delta)}</span>
                  {/if}
                  <button class="btn primary" disabled={!opAvailable("update")} onclick={openUpdateGate}>Aktualizovat…</button>
                </div>
              </div>

              {#if activeDiff}
                <div class="rounded-md border px-3 py-2 mb-3 flex flex-col gap-1.5 overflow-x-auto" style="background: var(--bg); border-color: var(--border);">
                  {#if diffMode === "recipe"}
                    <div class="flex items-center justify-between gap-3">
                      <div class="flex items-baseline gap-2 min-w-0">
                        <span class="mono text-[11.5px] w-20 shrink-0 select-none" style="color: var(--text-dim);">Running</span>
                        <span class="mono text-[12px] whitespace-nowrap">{activeDiff.runningSystem || "—"}</span>
                      </div>
                      {#if activeDiff.changed === false}
                        <span class="pill green shrink-0">Shodné</span>
                      {:else if activeDiff.changed === true}
                        <span class="pill accent shrink-0">Rozdíl</span>
                      {/if}
                    </div>
                    <div class="flex items-baseline gap-2 min-w-0">
                      <span class="mono text-[11.5px] w-20 shrink-0 select-none" style="color: var(--text-dim);">Recipe</span>
                      <span class="mono text-[12px] whitespace-nowrap">{activeDiff.recipeSystem || "—"}</span>
                    </div>
                  {:else}
                    <div class="flex items-baseline gap-2 min-w-0">
                      <span class="mono text-[11.5px] w-20 shrink-0 select-none" style="color: var(--text-dim);">Previous</span>
                      <span class="mono text-[12px] whitespace-nowrap">{activeDiff.previousGeneration || "—"}</span>
                    </div>
                    <div class="flex items-center justify-between gap-3">
                      <div class="flex items-baseline gap-2 min-w-0">
                        <span class="mono text-[11.5px] w-20 shrink-0 select-none" style="color: var(--text-dim);">Newer</span>
                        <span class="mono text-[12px] whitespace-nowrap">{activeDiff.newerGeneration || "—"}</span>
                      </div>
                      <span class="pill {activeDiff.activeIsNewer ? 'green' : 'amber'} shrink-0">
                        {activeDiff.activeIsNewer ? "active" : "not active"}
                      </span>
                    </div>
                  {/if}
                </div>

                <div class="flex items-center justify-between flex-wrap gap-2 mb-2.5">
                  <div class="flex items-center gap-1.5">
                    {#each [["ALL", "Vše"], ["U", "Aktualizováno"], ["A", "Přidáno"], ["R", "Odebráno"], ["D", "Downgrade"]] as [code, label]}
                      <button class="btn sm {diffFilter === code ? 'primary' : 'ghost'}" onclick={() => (diffFilter = code)}>{label}</button>
                    {/each}
                  </div>
                  <button class="btn sm ghost" onclick={() => (showRawDiff = !showRawDiff)}>{showRawDiff ? "Tabulka" : "Surový nvd výstup"}</button>
                </div>

                {#if showRawDiff}
                  <pre class="code-box max-h-96">{activeDiff.output || "(prázdný výstup)"}</pre>
                {:else if filteredChanges.length}
                  <div class="table-wrap">
                    <table>
                      <thead><tr><th class="w-20">Typ</th><th>Balíček</th><th>Verze</th></tr></thead>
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
                      ? (diffMode === "recipe" ? "Běžící systém přesně odpovídá receptu." : "Mezi porovnávanými generacemi nejsou žádné změny balíčků.")
                      : "Žádné položky pro zvolený filtr."}
                  </div>
                {/if}
              {:else}
                <div class="text-xs" style="color: var(--text-muted);">
                  Spusť <strong>diff</strong> nebo <strong>diffg</strong> pro zobrazení změn balíčků.
                </div>
              {/if}
            </div>

            {#if targetData["update-plan"]}
              {@const uplan = targetData["update-plan"]}
              <div class="card">
                <div class="flex items-center justify-between mb-2.5">
                  <span class="font-semibold text-xs">Update plán (read-only)</span>
                  <button class="btn" onclick={() => copyCli(uplan.command)}>Kopírovat CLI</button>
                </div>
                <pre class="code-box">{JSON.stringify(uplan, null, 2)}</pre>
              </div>
            {/if}

          {:else if activeTab === "backups"}
            <div class="flex flex-col gap-3.5">
              <div class="card">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <span class="font-semibold text-xs">Restic zálohy &amp; čerstvost</span>
                  <div class="flex items-center gap-1.5 flex-wrap">
                    <button
                      class="btn"
                      disabled={!opAvailable("backup-check")}
                      title={backupCheckCliCmd()}
                      onclick={runBackupCheck}
                    >Kontrola záloh</button>
                    <button
                      class="btn"
                      disabled={!opAvailable("backups") || (needsBackupAccess && !trimmedBackupAccess)}
                      title={needsBackupAccess && !trimmedBackupAccess ? "Restic backups vyžaduje --backup-access PRIVATE_CONTEXT_FILE" : backupsCliCmd()}
                      onclick={runBackups}
                    >Seznam záloh</button>
                    <button
                      class="btn primary"
                      disabled={!opAvailable("backup")}
                      onclick={openBackupGate}
                    >Zálohovat…</button>
                  </div>
                </div>
                {#if needsBackupAccess}
                  <div class="mb-3 p-2.5 rounded-md border flex flex-col gap-2" style="background: var(--bg); border-color: var(--border);">
                    <div class="flex flex-col gap-1">
                      <label class="text-[11px] font-medium" style="color: var(--text-muted);" for="backup-access-input">
                        Privátní kontext pro Restic (<code>--backup-access</code>)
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
                        <span>Použít <code>--backup-access</code> i pro <code>backup-check</code> (bez SSH na zdroj)</span>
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
                      <code>backups</code> čte zálohy přímo z úložiště (vyžaduje cestu výše). <code>backup-check</code> bez zaškrtnutí kontroluje přes SSH na serveru.
                    </div>
                  </div>
                {/if}
                {#if targetData["backup-check"]}
                  <pre class="code-box max-h-64 mb-3">{JSON.stringify(targetData["backup-check"], null, 2)}</pre>
                {/if}
                {#if targetData.backups?.snapshots?.length}
                  <div class="overflow-x-auto">
                    <table>
                      <thead><tr><th>Snapshot ID</th><th>Vytvořeno</th><th>Stav</th></tr></thead>
                      <tbody>
                        {#each targetData.backups.snapshots as snap}
                          <tr>
                            <td class="mono whitespace-nowrap">{snap.snapshotId}</td>
                            <td class="mono whitespace-nowrap" style="color: var(--text-muted);">{formatUtc(snap.createdAt)}</td>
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
                      Pro <strong>backups</strong> zadej cestu k <code>--backup-access</code> souboru; <strong>backup-check</strong> můžeš spustit rovnou přes zdroj.
                    {:else}
                      Klikni na <strong>backup-check</strong> nebo <strong>backups</strong>.
                    {/if}
                  </div>
                {/if}
              </div>

              <div class="card">
                <div class="flex items-center justify-between mb-3">
                  <span class="font-semibold text-xs">Lokální Btrfs snapshoty</span>
                  <div class="flex items-center gap-1.5">
                    <button class="btn" disabled={!opAvailable("snapshots")} title={`nixberry snapshots ${selectedName} --json`} onclick={() => runAction("snapshots")}>Seznam snapshotů</button>
                    <button class="btn primary" disabled={!opAvailable("snapshot")} onclick={openSnapshotGate}>Vytvořit snapshot…</button>
                  </div>
                </div>
                {#if targetData.snapshots}
                  <pre class="code-box max-h-80">{JSON.stringify(targetData.snapshots, null, 2)}</pre>
                {:else}
                  <div class="text-xs" style="color: var(--text-muted);">Klikni na <strong>snapshots</strong> pro načtení lokálních capture záznamů.</div>
                {/if}
              </div>
            </div>

          {:else if activeTab === "diagnostics"}
            <div class="card mb-4">
              <div class="flex items-center justify-between mb-3">
                <span class="font-semibold text-xs">Diagnostika (nixberry doctor {selectedName} --json)</span>
                <button class="btn" disabled={!opAvailable("doctor")} onclick={() => runAction("doctor")}>Spustit doctor</button>
              </div>
              {#if doctorChecks.length}
                <div class="table-wrap">
                  <table>
                    <thead><tr><th class="w-32">Kontrola</th><th class="w-24">Stav</th><th>Detail</th></tr></thead>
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
                <div class="text-xs" style="color: var(--text-muted);">Klikni na <strong>Spustit doctor</strong> pro živou kontrolu identity, sítě, služeb a disků.</div>
              {/if}
            </div>

            <div class="card">
              <div class="flex items-center justify-between mb-3">
                <span class="font-semibold text-xs">Náhled úklidu (nixberry cleanup {selectedName} --json)</span>
                <button class="btn" disabled={!opAvailable("cleanup")} onclick={() => runAction("cleanup")}>Načíst cleanup</button>
              </div>
              {#if cleanupReport?.targets?.[selectedName]?.generations?.length}
                <div class="table-wrap">
                  <table>
                    <thead><tr><th>Generace</th><th>Vytvořeno</th><th>Closure</th><th>Hodnocení</th><th>Ochrana</th></tr></thead>
                    <tbody>
                      {#each cleanupReport.targets[selectedName].generations as g}
                        <tr>
                          <td class="mono whitespace-nowrap">#{g.generation}</td>
                          <td class="mono whitespace-nowrap" style="color: var(--text-muted);">{formatUtc(g.timestamp)}</td>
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
                <div class="text-xs" style="color: var(--text-muted);">Klikni na <strong>Načíst cleanup</strong> (čistě read-only, nic nemaže).</div>
              {/if}
            </div>

          {:else if activeTab === "deployment"}
            {#if isAbsent || luksNeedsGuide}
              <div
                class="card mb-4"
                style="border-color: {isEncrypted ? 'var(--amber-border)' : 'var(--accent-border)'}; background: {isEncrypted ? 'var(--amber-soft)' : 'var(--accent-soft)'};"
              >
                {#if isEncrypted}
                  <div class="flex items-start justify-between gap-3 flex-wrap mb-2.5">
                    <div>
                      <div class="font-semibold text-xs">
                        Šifrovaný VM ({selectedTarget.security?.mode?.toUpperCase()}){selectedTarget.offline ? " · offline" : ""} — interaktivní příprava v terminálu
                      </div>
                      <div class="text-xs mt-1" style="color: var(--text-muted);">
                        <code>prepare-image</code>{selectedTarget.offline ? " vyžaduje interaktivní LUKS heslo před exportem." : " i první odemčení při reproduce vyžadují interaktivní LUKS heslo v terminálu (hesla do prohlížeče nepřenášíme)."}
                      </div>
                    </div>
                    <div class="flex items-center gap-1.5 flex-wrap">
                      <button class="btn" onclick={() => runAction("prepare-image-plan")}>prepare-image --dry-run</button>
                      <button class="btn primary" onclick={() => openTerminal(selectedName, "prepare-image")}>prepare-image (terminál)</button>
                      <button class="btn" onclick={() => copyCli(luksDeployScript)}>Kopírovat příkazy</button>
                    </div>
                  </div>
                  <pre class="code-box">{luksDeployScript}</pre>
                  {#if !selectedTarget.offline}
                    <div class="flex items-center justify-between gap-2 flex-wrap mt-2.5 pt-2.5 border-t" style="border-color: var(--border);">
                      <div class="text-[11.5px]" style="color: var(--text-muted);">
                        Odemknout běžící initrd (volitelně s ruční IP adresou):
                      </div>
                      <div class="flex items-center gap-1.5 flex-wrap">
                        <input
                          bind:value={unlockAddressInput}
                          placeholder="IP adresa (volitelné)"
                          aria-label="IP adresa pro unlock"
                          class="field mono w-44"
                        />
                        <button
                          class="btn"
                          onclick={() => openTerminal(selectedName, "unlock", { address: unlockAddressInput })}
                        >unlock (terminál)</button>
                      </div>
                    </div>
                  {/if}
                {:else if selectedTarget.offline}
                  <div class="flex items-center justify-between gap-3 flex-wrap">
                    <div>
                      <div class="font-semibold text-xs">Offline deklarace — bez správy hypervizoru</div>
                      <div class="text-xs mt-0.5" style="color: var(--text-muted);">
                        Připrav offline balíček (disk/ISO + manifest + recept) přes <strong>Exportovat balíček…</strong> níže.
                      </div>
                    </div>
                    <button class="btn primary" disabled={!opAvailable("export")} onclick={openExportGate}>Exportovat balíček…</button>
                  </div>
                {:else if canWebDeploy}
                  <div class="flex items-center justify-between gap-3 flex-wrap">
                    <div>
                      <div class="font-semibold text-xs">VM zatím existuje jen jako deklarace (stav: absent)</div>
                      <div class="text-xs mt-0.5" style="color: var(--text-muted);">
                        <code>update</code> vyžaduje běžící SSH. Pro první vytvoření, import/instalaci a ověření bootu spusť <strong>Nasadit VM…</strong>.
                      </div>
                    </div>
                    <button class="btn primary" onclick={openReproduceGate}>Nasadit VM…</button>
                  </div>
                {/if}
              </div>
            {/if}

            <div class="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
              <div class="card">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <span class="font-semibold text-xs">Pre-flight plán &amp; nasazení</span>
                  <div class="flex items-center gap-1.5">
                    <button class="btn" disabled={!opAvailable("plan")} onclick={() => runAction("plan")}>Načíst plán</button>
                    {#if canWebDeploy}
                      <button class="btn primary" onclick={openReproduceGate}>Nasadit VM…</button>
                    {/if}
                  </div>
                </div>
                {#if targetData.plan}
                  <pre class="code-box max-h-96">{JSON.stringify(targetData.plan, null, 2)}</pre>
                {:else}
                  <div class="text-xs" style="color: var(--text-muted);">Spustí read-only ověření hypervizoru / RPi bez vytváření VM nebo zápisu na disk.</div>
                {/if}
              </div>

              <div class="card">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <span class="font-semibold text-xs">Reset VM</span>
                  <div class="flex items-center gap-1.5">
                    <button class="btn" disabled={!opAvailable("reset") || !selectedTarget.allowReset} onclick={() => runAction("reset-plan")}>Načíst reset plán</button>
                    <button
                      class="btn"
                      style="border-color: var(--red-border); color: var(--red);"
                      disabled={!opAvailable("reset") || !selectedTarget.allowReset}
                      onclick={openResetGate}
                    >Resetovat VM…</button>
                  </div>
                </div>
                {#if !selectedTarget.allowReset}
                  <div class="text-xs" style="color: var(--text-muted);">Odstranění není povoleno (`allowReset = false`).</div>
                {:else if targetData["reset-plan"]}
                  <pre class="code-box max-h-96">{JSON.stringify(targetData["reset-plan"], null, 2)}</pre>
                {:else}
                  <div class="text-xs" style="color: var(--text-muted);">Ověří disky, snapshoty a symlinky bez vypnutí nebo mazání.</div>
                {/if}
              </div>

              <div class="card xl:col-span-2">
                <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                  <span class="font-semibold text-xs">Offline export balíčku</span>
                  <button class="btn primary" disabled={!opAvailable("export")} onclick={openExportGate}>Exportovat balíček…</button>
                </div>
                <div class="flex flex-col sm:flex-row gap-2 items-stretch sm:items-center">
                  <input
                    bind:value={exportOutputDir}
                    placeholder={`/tmp/${selectedName}-offline`}
                    aria-label="Výstupní adresář pro offline export"
                    class="field flex-1 mono"
                  />
                  <span class="text-xs" style="color: var(--text-dim);">Nový cílový adresář mimo recept (`--output`).</span>
                </div>
              </div>
            </div>
          {/if}
        </div>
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
      aria-label="Změnit výšku log draweru"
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
          >Logy</button>
          <button
            class="btn {drawerMode === 'terminal' ? 'primary' : 'ghost'}"
            onclick={() => { drawerMode = "terminal"; drawerOpen = true; if (drawerHeight < 320) drawerHeight = 320; }}
          >
            Terminál{#if runningTerminalCount > 0} ({runningTerminalCount}){/if}
          </button>
        </div>
        <span class="mono text-xs truncate" style="color: var(--text-muted);">
          {drawerMode === "terminal"
            ? (terminalSessions.find((s) => s.id === activeTerminalId)?.cmd || "Lokální PTY terminál")
            : (activeJob?.cmd || "—")}
        </span>
      </div>
      <div class="flex items-center gap-2 shrink-0">
        {#if drawerMode === "terminal"}
          <span class="pill {runningTerminalCount > 0 ? 'green' : ''}">
            {runningTerminalCount > 0 ? `${runningTerminalCount} aktivní` : "idle"}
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
              <button class="btn sm {drawerView === 'stderr' ? 'primary' : 'ghost'}" onclick={() => { drawerView = "stderr"; drawerAutoFollow = true; }}>stderr (průběh)</button>
              <button class="btn sm {drawerView === 'stdout' ? 'primary' : 'ghost'}" onclick={() => { drawerView = "stdout"; drawerAutoFollow = true; }}>stdout (JSON)</button>
            </div>
            <div class="flex items-center gap-1.5">
              {#if !drawerAutoFollow}
                <button
                  class="btn sm ghost"
                  onclick={() => { drawerAutoFollow = true; if (drawerLogEl) drawerLogEl.scrollTop = drawerLogEl.scrollHeight; }}
                >↓ Konec logu</button>
              {/if}
              <button class="btn sm" disabled={!activeJob} onclick={() => copyCli(activeJob?.cmd)}>Kopírovat CLI</button>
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
    aria-label="Paleta příkazů"
    tabindex="-1"
    onclick={(e) => { if (e.target === e.currentTarget) paletteOpen = false; }}
    onkeydown={(e) => { if (e.key === "Escape") paletteOpen = false; }}
  >
    <div class="w-full max-w-[560px] rounded-xl border overflow-hidden shadow-2xl" style="background: var(--bg-elev); border-color: var(--border-strong);">
      <div class="px-3.5 py-2.5 border-b flex items-center gap-2" style="border-color: var(--border);">
        <input
          bind:this={paletteInput}
          bind:value={paletteQuery}
          placeholder="Napiš akci nebo cíl (doctor, diff, verify, broucek…)"
          aria-label="Hledat akci nebo cíl"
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
          <div class="p-3 text-xs" style="color: var(--text-muted);">Nic nenalezeno.</div>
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

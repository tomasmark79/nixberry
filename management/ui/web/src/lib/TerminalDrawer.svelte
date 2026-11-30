<script>
  import { Terminal } from "@xterm/xterm";
  import { FitAddon } from "@xterm/addon-fit";
  import "@xterm/xterm/css/xterm.css";
  import { resizeTerminal, sendTerminalInput, streamTerminal } from "./api.js";

  let {
    sessions = [],
    activeSessionId = null,
    theme = "dark",
    visible = true,
    onSelectSession,
    onCloseSession,
    onSessionUpdate,
    onCopyCli
  } = $props();

  const instances = new Map();

  function getXtermTheme(mode) {
    if (mode === "light") {
      return {
        background: "#ffffff",
        foreground: "#1e293b",
        cursor: "#2563eb",
        selectionBackground: "rgba(37, 99, 235, 0.22)",
        black: "#0f172a",
        red: "#dc2626",
        green: "#16a34a",
        yellow: "#ca8a04",
        blue: "#2563eb",
        magenta: "#9333ea",
        cyan: "#0891b2",
        white: "#f1f5f9"
      };
    }
    return {
      background: "#0b0e14",
      foreground: "#e2e8f0",
      cursor: "#7aa7ff",
      selectionBackground: "rgba(91, 140, 255, 0.3)",
      black: "#0f172a",
      red: "#f87171",
      green: "#4ade80",
      yellow: "#fbbf24",
      blue: "#60a5fa",
      magenta: "#c084fc",
      cyan: "#22d3ee",
      white: "#e2e8f0"
    };
  }

  let activeSession = $derived(sessions.find((s) => s.id === activeSessionId) || sessions[0] || null);

  $effect(() => {
    const xtermTheme = getXtermTheme(theme);
    for (const inst of instances.values()) {
      inst.term.options.theme = xtermTheme;
    }
  });

  $effect(() => {
    if (!visible || !activeSessionId) return;
    const inst = instances.get(activeSessionId);
    if (!inst) return;
    queueMicrotask(() => {
      inst.fitAndSync();
      inst.term.focus();
    });
  });

  function mountTerminal(node, session) {
    const sessionId = session.id;
    const term = new Terminal({
      cursorBlink: true,
      fontSize: 12.5,
      fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
      scrollback: 5000,
      theme: getXtermTheme(theme)
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(node);

    let lastCols = 0;
    let lastRows = 0;
    let exited = session.status !== "running";

    const fitAndSync = () => {
      if (!node.offsetWidth || !node.offsetHeight) return;
      try {
        fitAddon.fit();
      } catch {
        return;
      }
      if (!exited && term.cols > 0 && term.rows > 0 && (term.cols !== lastCols || term.rows !== lastRows)) {
        lastCols = term.cols;
        lastRows = term.rows;
        resizeTerminal(sessionId, term.cols, term.rows).catch(() => {});
      }
    };

    const dataDisposable = term.onData((data) => {
      if (exited) return;
      sendTerminalInput(sessionId, data).catch(() => {});
    });

    const stopStream = streamTerminal(sessionId, {
      onData: (bytes) => {
        term.write(bytes);
      },
      onExit: (summary) => {
        exited = true;
        onSessionUpdate?.(summary);
        const code = summary?.exitCode ?? "?";
        term.write(`\r\n\x1b[2m[nixberry] Session ended (exit ${code}).\x1b[0m\r\n`);
      },
      onError: (err) => {
        onSessionUpdate?.({ id: sessionId, error: err?.message || String(err) });
      }
    });

    const resizeObserver = new ResizeObserver(() => {
      fitAndSync();
    });
    resizeObserver.observe(node);

    instances.set(sessionId, { term, fitAddon, fitAndSync });
    queueMicrotask(() => {
      fitAndSync();
      term.focus();
    });

    return {
      destroy() {
        instances.delete(sessionId);
        resizeObserver.disconnect();
        stopStream();
        dataDisposable.dispose();
        term.dispose();
      }
    };
  }
</script>

<div class="flex-1 grid grid-cols-[200px_1fr] lg:grid-cols-[240px_1fr] min-h-0 overflow-hidden">
  <!-- Session list -->
  <div class="border-r overflow-y-auto p-1.5 flex flex-col gap-1" style="border-color: var(--border);">
    {#if sessions.length === 0}
      <div class="p-2.5 text-xs" style="color: var(--text-muted);">
        Žádná aktivní terminálová relace. Použij tlačítko <strong>SSH</strong>, <strong>Unlock</strong> nebo <strong>Prepare-image</strong> u vybraného cíle.
      </div>
    {:else}
      {#each sessions as session (session.id)}
        {@const isActive = activeSession?.id === session.id}
        <div
          class="rounded-md px-2 py-1.5 border flex items-start justify-between gap-1.5 cursor-pointer"
          style="background: {isActive ? 'var(--bg-active)' : 'transparent'}; border-color: {isActive ? 'var(--border-strong)' : 'transparent'};"
          role="button"
          tabindex="0"
          onclick={() => onSelectSession?.(session.id)}
          onkeydown={(e) => { if (e.key === "Enter" || e.key === " ") onSelectSession?.(session.id); }}
        >
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-1.5">
              <span class="dot {session.status === 'running' ? 'running' : (session.status === 'error' ? 'error' : 'stopped')}"></span>
              <span class="font-semibold text-[11.5px] truncate">{session.target}</span>
              <span class="pill mono" style="font-size: 9.5px; padding: 0 5px;">{session.mode}</span>
            </div>
            <div class="mono text-[10.5px] truncate mt-0.5" style="color: var(--text-dim);">
              {session.status}{session.exitCode !== null && session.exitCode !== undefined ? ` (${session.exitCode})` : ""}
            </div>
          </div>
          <button
            class="btn sm ghost"
            style="width: 22px; padding: 0;"
            title="Ukončit a zavřít relaci"
            aria-label="Ukončit a zavřít relaci"
            onclick={(e) => { e.stopPropagation(); onCloseSession?.(session.id); }}
          >×</button>
        </div>
      {/each}
    {/if}
  </div>

  <!-- Active xterm pane -->
  <div class="flex flex-col min-h-0 overflow-hidden">
    {#if activeSession}
      <div class="flex items-center justify-between px-3 py-1.5 border-b gap-2" style="border-color: var(--border);">
        <div class="flex items-center gap-2 min-w-0">
          <span class="pill {activeSession.status === 'running' ? 'green' : (activeSession.status === 'error' ? 'red' : '')}" style="font-size: 10.5px;">
            {activeSession.status}
          </span>
          <span class="mono text-[11.5px] truncate" style="color: var(--text-muted);" title={activeSession.cmd}>
            {activeSession.cmd}
          </span>
        </div>
        <div class="flex items-center gap-1.5 shrink-0">
          <span class="text-[10.5px] hidden sm:inline" style="color: var(--text-dim);">127.0.0.1 PTY · vstupy se nelogují</span>
          <button class="btn sm" onclick={() => onCopyCli?.(activeSession.cmd)}>Kopírovat CLI</button>
          <button
            class="btn sm"
            style="border-color: var(--red-border); color: var(--red);"
            onclick={() => onCloseSession?.(activeSession.id)}
          >Zavřít relaci</button>
        </div>
      </div>
    {/if}

    <div class="flex-1 relative min-h-0 overflow-hidden" style="background: {theme === 'light' ? '#ffffff' : '#0b0e14'};">
      {#if sessions.length === 0}
        <div class="h-full grid place-items-center text-xs p-4 text-center" style="color: var(--text-muted);">
          Lokální webový terminál běží přes Python PTY přímo nad <code>nixberry</code> CLI na <code>127.0.0.1</code> (vhodné pro SSH, LUKS unlock i prepare-image).
        </div>
      {:else}
        {#each sessions as session (session.id)}
          <div
            class="absolute inset-0 p-2"
            style="display: {activeSession?.id === session.id ? 'block' : 'none'};"
            use:mountTerminal={session}
          ></div>
        {/each}
      {/if}
    </div>
  </div>
</div>

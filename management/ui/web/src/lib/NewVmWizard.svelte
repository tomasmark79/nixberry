<script>
  import { apiJson } from "./api.js";

  let {
    open = false,
    lang = "cs",
    onClose,
    onCopyCli,
    onCreated
  } = $props();

  let options = $state({
    backends: ["libvirt", "proxmox", "hyperv", "virtualbox", "vmware"],
    configurations: ["default"],
    hostsByBackend: {}
  });

  let name = $state("vm-demo-new");
  let backend = $state("libvirt");
  let offline = $state(false);
  let host = $state("");
  let configuration = $state("default");
  let method = $state("image");
  let filesystem = $state("ext4");
  let security = $state("none");

  let optionsLoaded = $state(false);
  let optionsError = $state("");
  let previewLoading = $state(false);
  let previewError = $state("");
  let previewData = $state(null);
  let previewCli = $state("");
  let previewSeq = 0;
  let creating = $state(false);
  let debounceTimer = null;

  let backendHosts = $derived(options.hostsByBackend?.[backend] || []);

  async function loadOptions() {
    optionsLoaded = false;
    optionsError = "";
    try {
      const data = await apiJson("/api/scaffold/options", { lang });
      options = data;
      optionsLoaded = true;
      if (!data.configurations.includes(configuration)) {
        configuration = data.configurations[0] || "default";
      }
      syncDefaultHost();
    } catch (err) {
      optionsError = err.message || String(err);
      previewError = optionsError;
    }
  }

  function syncDefaultHost() {
    const hosts = options.hostsByBackend?.[backend] || [];
    if (offline) {
      host = "";
    } else if (hosts.length === 0) {
      host = "";
    } else if (!hosts.includes(host)) {
      host = hosts[0];
    }
  }

  async function fetchPreview(seq) {
    if (!open) return;
    previewLoading = true;
    previewError = "";
    try {
      const payload = {
        name: name.trim(),
        backend,
        offline,
        host: offline ? null : (host || null),
        configuration,
        method,
        filesystem,
        security,
        dryRun: true
      };
      const res = await apiJson("/api/scaffold/vm", { method: "POST", lang, body: payload });
      if (seq !== previewSeq) return;
      previewData = res.result;
      previewCli = res.cliCommand.replace(" --dry-run", "");
    } catch (err) {
      if (seq !== previewSeq) return;
      previewData = null;
      previewError = err.message || String(err);
    } finally {
      if (seq === previewSeq) {
        previewLoading = false;
      }
    }
  }

  function schedulePreview() {
    clearTimeout(debounceTimer);
    const seq = ++previewSeq;
    previewData = null;
    previewLoading = true;
    debounceTimer = setTimeout(() => fetchPreview(seq), 220);
  }

  $effect(() => {
    if (open) {
      loadOptions().then(schedulePreview);
    }
  });

  $effect(() => {
    // Re-run preview whenever any form field changes while open.
    if (!open) return;
    void [name, backend, offline, host, configuration, method, filesystem, security];
    schedulePreview();
  });

  async function createDeclaration() {
    creating = true;
    previewError = "";
    try {
      const payload = {
        name: name.trim(),
        backend,
        offline,
        host: offline ? null : (host || null),
        configuration,
        method,
        filesystem,
        security,
        dryRun: false,
        confirm: true
      };
      const res = await apiJson("/api/scaffold/vm", { method: "POST", lang, body: payload });
      onCreated?.(res.result, res.cliCommand, res.stderr || "");
    } catch (err) {
      previewError = err.message || String(err);
    } finally {
      creating = false;
    }
  }
</script>

{#if open}
  <div
    class="fixed inset-0 z-50 flex items-center justify-center p-5"
    style="background: rgba(5, 8, 14, 0.68); backdrop-filter: blur(3px);"
    role="dialog"
    aria-modal="true"
    tabindex="-1"
    onclick={(e) => { if (e.target === e.currentTarget) onClose?.(); }}
    onkeydown={(e) => { if (e.key === "Escape") onClose?.(); }}
  >
    <div
      class="w-full max-w-[960px] max-h-[88vh] rounded-xl border flex flex-col overflow-hidden shadow-2xl"
      style="background: var(--bg-elev); border-color: var(--border-strong);"
    >
      <div class="px-4 py-3.5 border-b flex items-center justify-between gap-3" style="border-color: var(--border);">
        <div>
          <h2 class="m-0 text-[15.5px] font-semibold">Nová deklarace VM (<span class="mono">new-*-vm</span>)</h2>
          <div class="text-xs mt-0.5" style="color: var(--text-muted);">
            Živý náhled přímo z <span class="mono">nixberry new-*-vm --dry-run --json</span> (nevytváří VM, zapisuje jen <span class="mono">machines/vm/</span>)
          </div>
        </div>
        <button class="btn ghost" onclick={() => onClose?.()} aria-label="Zavřít">✕</button>
      </div>

      <div class="p-4 overflow-y-auto flex-1">
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div class="flex flex-col gap-3">
            <div class="grid grid-cols-2 gap-2.5">
              <div class="col-span-2 flex flex-col gap-1">
                <label class="text-xs font-medium" style="color: var(--text-muted);" for="wiz-name">Název cíle (1–40 znaků: a-z, 0-9, -)</label>
                <input
                  id="wiz-name"
                  bind:value={name}
                  class="rounded-md px-2.5 py-1.5 text-xs border outline-none mono"
                  style="background: var(--bg); border-color: var(--border); color: var(--text);"
                />
              </div>

              <div class="flex flex-col gap-1">
                <label class="text-xs font-medium" style="color: var(--text-muted);" for="wiz-backend">Platforma (backend)</label>
                <select
                  id="wiz-backend"
                  bind:value={backend}
                  onchange={syncDefaultHost}
                  class="rounded-md px-2.5 py-1.5 text-xs border outline-none"
                  style="background: var(--bg); border-color: var(--border); color: var(--text);"
                >
                  {#each options.backends as b}
                    <option value={b}>{b}</option>
                  {/each}
                </select>
              </div>

              <div class="flex flex-col gap-1">
                <label class="text-xs font-medium" style="color: var(--text-muted);" for="wiz-mode">Režim hypervizoru</label>
                <select
                  id="wiz-mode"
                  value={offline ? "offline" : "online"}
                  onchange={(e) => { offline = e.currentTarget.value === "offline"; syncDefaultHost(); }}
                  class="rounded-md px-2.5 py-1.5 text-xs border outline-none"
                  style="background: var(--bg); border-color: var(--border); color: var(--text);"
                >
                  <option value="online">Spravovaný host</option>
                  <option value="offline">Offline (--offline)</option>
                </select>
              </div>

              {#if !offline}
                <div class="col-span-2 flex flex-col gap-1">
                  <label class="text-xs font-medium" style="color: var(--text-muted);" for="wiz-host">Host (hosts.local.nix)</label>
                  {#if optionsError}
                    <div class="text-xs px-2.5 py-1.5 rounded-md border" style="background: var(--red-soft); color: var(--red); border-color: rgba(248, 113, 113, 0.4);">
                      Nepodařilo se načíst hosty ze serveru ({optionsError}) — zkontroluj, že běží <span class="mono">./nixberry ui</span> na stejném portu.
                    </div>
                  {:else if !optionsLoaded}
                    <div class="text-xs px-2.5 py-1.5 rounded-md border" style="background: var(--bg); border-color: var(--border); color: var(--text-muted);">
                      Načítám deklarované hosty z <span class="mono">hosts.nix</span>…
                    </div>
                  {:else if backendHosts.length}
                    <select
                      id="wiz-host"
                      bind:value={host}
                      class="rounded-md px-2.5 py-1.5 text-xs border outline-none mono"
                      style="background: var(--bg); border-color: var(--border); color: var(--text);"
                    >
                      {#each backendHosts as h}
                        <option value={h}>{h}</option>
                      {/each}
                    </select>
                  {:else}
                    <div class="text-xs px-2.5 py-1.5 rounded-md border" style="background: var(--amber-soft); border-color: rgba(245, 158, 11, 0.4);">
                      Pro backend <span class="mono">{backend}</span> není deklarován žádný host — přepni na <strong>Offline</strong>.
                    </div>
                  {/if}
                </div>
              {/if}

              <div class="flex flex-col gap-1">
                <label class="text-xs font-medium" style="color: var(--text-muted);" for="wiz-config">Konfigurace</label>
                <select
                  id="wiz-config"
                  bind:value={configuration}
                  class="rounded-md px-2.5 py-1.5 text-xs border outline-none mono"
                  style="background: var(--bg); border-color: var(--border); color: var(--text);"
                >
                  {#each options.configurations as cfg}
                    <option value={cfg}>{cfg}</option>
                  {/each}
                </select>
              </div>

              <div class="flex flex-col gap-1">
                <label class="text-xs font-medium" style="color: var(--text-muted);" for="wiz-method">Metoda nasazení</label>
                <select
                  id="wiz-method"
                  bind:value={method}
                  class="rounded-md px-2.5 py-1.5 text-xs border outline-none"
                  style="background: var(--bg); border-color: var(--border); color: var(--text);"
                >
                  <option value="image">image</option>
                  <option value="iso">iso</option>
                </select>
              </div>

              <div class="flex flex-col gap-1">
                <label class="text-xs font-medium" style="color: var(--text-muted);" for="wiz-fs">Souborový systém</label>
                <select
                  id="wiz-fs"
                  bind:value={filesystem}
                  class="rounded-md px-2.5 py-1.5 text-xs border outline-none"
                  style="background: var(--bg); border-color: var(--border); color: var(--text);"
                >
                  <option value="ext4">ext4</option>
                  <option value="btrfs">btrfs</option>
                </select>
              </div>

              <div class="flex flex-col gap-1">
                <label class="text-xs font-medium" style="color: var(--text-muted);" for="wiz-sec">Šifrování</label>
                <select
                  id="wiz-sec"
                  bind:value={security}
                  class="rounded-md px-2.5 py-1.5 text-xs border outline-none"
                  style="background: var(--bg); border-color: var(--border); color: var(--text);"
                >
                  <option value="none">none</option>
                  <option value="luks">luks</option>
                </select>
              </div>
            </div>

            {#if previewError}
              <div class="p-2.5 rounded-md text-xs border" style="background: var(--red-soft); color: var(--red); border-color: rgba(248, 113, 113, 0.4);">
                {previewError}
              </div>
            {/if}

            {#if previewCli}
              <div>
                <div class="text-xs font-medium mb-1" style="color: var(--text-muted);">Ekvivalentní CLI příkaz</div>
                <pre class="code-box">{previewCli}</pre>
              </div>
            {/if}
          </div>

          <div class="min-w-0 flex flex-col">
            <div class="flex items-center justify-between mb-1">
              <span class="text-xs font-medium" style="color: var(--text-muted);">
                Náhled <span class="mono">{previewData?.path || `machines/vm/${name.trim() || "..."}.nix`}</span>
              </span>
              {#if previewLoading}
                <span class="text-xs" style="color: var(--text-dim);">načítám…</span>
              {/if}
            </div>
            <pre class="code-box flex-1 max-h-[380px] overflow-auto">{previewData?.content || "# Náhled se zobrazí po validaci parametrů."}</pre>
          </div>
        </div>
      </div>

      <div
        class="px-4 py-3 border-t flex items-center justify-between gap-3"
        style="background: var(--bg-panel); border-color: var(--border);"
      >
        <button class="btn" disabled={!previewCli} onclick={() => onCopyCli?.(previewCli)}>Copy as CLI</button>
        <div class="flex items-center gap-2">
          <button class="btn" onclick={() => onClose?.()}>Zavřít</button>
          <button
            class="btn primary"
            disabled={creating || previewLoading || !previewData || Boolean(previewError)}
            onclick={createDeclaration}
          >
            {creating ? "Zapisuji…" : "Vytvořit deklaraci"}
          </button>
        </div>
      </div>
    </div>
  </div>
{/if}

<script>
  let {
    open = false,
    title = "",
    cliCommand = "",
    targetName = "",
    planData = null,
    planLoading = false,
    planError = "",
    destructive = false,
    checklist = [],
    confirmLabel = "Spustit --apply",
    onClose,
    onCopyCli,
    onConfirm
  } = $props();

  let typedTarget = $state("");

  $effect(() => {
    if (open) {
      typedTarget = "";
    }
  });

  let canConfirm = $derived(
    !planLoading && !planError && (!destructive || typedTarget.trim() === targetName)
  );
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
      class="w-full max-w-[900px] max-h-[88vh] rounded-xl border flex flex-col overflow-hidden shadow-2xl"
      style="background: var(--bg-elev); border-color: var(--border-strong);"
    >
      <div class="px-4 py-3.5 border-b flex items-center justify-between gap-3" style="border-color: var(--border);">
        <div class="min-w-0">
          <h2 class="m-0 text-[15.5px] font-semibold">{title}</h2>
          {#if cliCommand}
            <div class="mono text-xs mt-0.5 truncate" style="color: var(--text-muted);">{cliCommand}</div>
          {/if}
        </div>
        <button class="btn ghost" onclick={() => onClose?.()} aria-label="Zavřít">✕</button>
      </div>

      <div class="p-4 overflow-y-auto flex-1">
        {#if destructive}
          <div
            class="px-3.5 py-2.5 rounded-lg border text-xs mb-4"
            style="background: var(--amber-soft); border-color: rgba(245, 158, 11, 0.4); color: var(--text);"
          >
            <strong>Destruktivní operace:</strong> před smazáním VM a disku proběhne revalidace vlastníka, snapshotů a symlinků. Deklarace v <span class="mono">machines/vm/</span> zůstane zachována.
          </div>
        {/if}

        <div class="grid grid-cols-1 md:grid-cols-[1.2fr_0.8fr] gap-4">
          <div class="min-w-0">
            <div class="text-xs font-medium mb-1.5" style="color: var(--text-muted);">Ověřený plán (dry-run JSON)</div>
            {#if planLoading}
              <div class="code-box text-xs" style="color: var(--text-muted);">Načítám živý plán z CLI…</div>
            {:else if planError}
              <div class="p-3 rounded-md text-xs border" style="background: var(--red-soft); color: var(--red); border-color: rgba(248, 113, 113, 0.4);">
                {planError}
              </div>
            {:else if planData}
              <pre class="code-box max-h-80">{JSON.stringify(planData, null, 2)}</pre>
            {:else}
              <div class="code-box text-xs" style="color: var(--text-muted);">Plán není k dispozici.</div>
            {/if}
          </div>

          <div class="flex flex-col gap-2">
            <div class="text-xs font-medium mb-0.5" style="color: var(--text-muted);">Bezpečnostní checklist</div>
            {#each checklist as item}
              <div
                class="flex items-start gap-2 p-2.5 rounded-md border text-xs"
                style="background: var(--bg-panel); border-color: var(--border);"
              >
                <span style="color: {item.tone === 'warn' ? 'var(--amber)' : (item.tone === 'info' ? 'var(--accent-text)' : 'var(--green)')};">
                  {item.tone === "warn" ? "!" : (item.tone === "info" ? "i" : "✓")}
                </span>
                <div>
                  <div class="font-semibold">{item.title}</div>
                  {#if item.detail}
                    <div class="mt-0.5" style="color: var(--text-dim);">{item.detail}</div>
                  {/if}
                </div>
              </div>
            {/each}

            {#if destructive}
              <div class="mt-2 flex flex-col gap-1.5">
                <label class="text-xs font-medium" style="color: var(--text-muted);" for="gate-confirm-target">
                  Pro odemknutí opiš přesný název cíle (<span class="mono">{targetName}</span>):
                </label>
                <input
                  id="gate-confirm-target"
                  bind:value={typedTarget}
                  placeholder={targetName}
                  autocomplete="off"
                  class="rounded-md px-2.5 py-1.5 text-xs border outline-none mono"
                  style="background: var(--bg); border-color: var(--border-strong); color: var(--text);"
                />
              </div>
            {/if}
          </div>
        </div>
      </div>

      <div
        class="px-4 py-3 border-t flex items-center justify-between gap-3"
        style="background: var(--bg-panel); border-color: var(--border);"
      >
        <button class="btn" disabled={!cliCommand} onclick={() => onCopyCli?.(cliCommand)}>Copy as CLI</button>
        <div class="flex items-center gap-2">
          <button class="btn" onclick={() => onClose?.()}>Zrušit</button>
          <button
            class="btn {destructive ? '' : 'primary'}"
            style={destructive ? "background: var(--red); border-color: var(--red); color: #ffffff;" : ""}
            disabled={!canConfirm}
            onclick={() => onConfirm?.(typedTarget.trim())}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  </div>
{/if}

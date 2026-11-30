<script>
  let {
    title = "",
    subtitle = "",
    tone = "accent",
    cliScript = "",
    compact = false,
    steps = [],
    onCopyCli
  } = $props();

  let cardStyle = $derived.by(() => {
    if (tone === "amber") {
      return "border-color: var(--amber-border); background: var(--amber-soft);";
    }
    if (tone === "red") {
      return "border-color: var(--red-border); background: var(--red-soft);";
    }
    if (tone === "accent") {
      return "border-color: var(--accent-border); background: var(--accent-soft);";
    }
    return "";
  });

  function stepBadgeClass(status) {
    if (status === "ok") return "green";
    if (status === "running") return "accent";
    if (status === "error") return "red";
    return "";
  }

  function stepBadgeGlyph(status, idx) {
    if (status === "ok") return "✓";
    if (status === "running") return "●";
    if (status === "error") return "!";
    return String(idx + 1);
  }
</script>

<div class="card mb-4" style={cardStyle}>
  <div class="flex items-start justify-between gap-3 flex-wrap {compact ? 'mb-2.5' : 'mb-3'}">
    <div class="min-w-0">
      <div class="font-semibold text-xs">{title}</div>
      {#if subtitle}
        <div class="text-xs mt-0.5" style="color: var(--text-muted);">{subtitle}</div>
      {/if}
    </div>
    {#if cliScript}
      <button class="btn sm" onclick={() => onCopyCli?.(cliScript)}>Copy CLI</button>
    {/if}
  </div>

  {#if compact}
    <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-2">
      {#each steps as step, idx (step.id)}
        <div
          class="rounded-md border px-2.5 py-2 flex flex-col justify-between gap-2 min-w-0"
          style="background: var(--bg-panel); border-color: var(--border);"
        >
          <div class="flex items-start gap-2 min-w-0">
            <span class="pill mono shrink-0 {stepBadgeClass(step.status)}" style="min-width: 22px; justify-content: center; padding: 1px 6px;">
              {stepBadgeGlyph(step.status, idx)}
            </span>
            <div class="min-w-0">
              <div class="text-xs font-semibold leading-snug">{step.title}</div>
              {#if step.detail}
                <div class="text-[11px] mt-0.5" style="color: var(--text-dim);">{step.detail}</div>
              {/if}
            </div>
          </div>
          <div class="flex items-center gap-1.5 flex-wrap">
            {#each step.actions || [] as act}
              <button
                class="btn sm {act.primary ? 'primary' : ''}"
                style={act.danger ? "border-color: var(--red-border); color: var(--red);" : ""}
                disabled={Boolean(act.disabled)}
                title={act.title}
                onclick={act.onClick}
              >{act.label}</button>
            {/each}
          </div>
        </div>
      {/each}
    </div>
  {:else}
    <div class="flex flex-col gap-2">
      {#each steps as step, idx (step.id)}
        <div
          class="rounded-md border px-3 py-2 flex items-center justify-between gap-3 flex-wrap"
          style="background: var(--bg-panel); border-color: var(--border);"
        >
          <div class="flex items-center gap-2.5 min-w-0 flex-1">
            <span class="pill mono shrink-0 {stepBadgeClass(step.status)}" style="min-width: 24px; justify-content: center; padding: 1px 6px;">
              {stepBadgeGlyph(step.status, idx)}
            </span>
            <div class="min-w-0">
              <div class="text-xs font-semibold">{step.title}</div>
              {#if step.detail}
                <div class="text-[11.5px]" style="color: var(--text-muted);">{step.detail}</div>
              {/if}
            </div>
          </div>
          <div class="flex items-center gap-1.5 flex-wrap">
            {#each step.inputs || [] as inp}
              {#if inp.type === "checkbox"}
                <label class="inline-flex items-center gap-1.5 text-xs cursor-pointer px-1" style="color: var(--text-muted);">
                  <input
                    type="checkbox"
                    checked={Boolean(inp.value)}
                    onchange={(e) => inp.onChange?.(e.currentTarget.checked)}
                  />
                  <span>{inp.label}</span>
                </label>
              {:else}
                <input
                  type="text"
                  value={inp.value}
                  placeholder={inp.placeholder}
                  aria-label={inp.ariaLabel || inp.placeholder}
                  class="field mono {inp.widthClass || 'w-44'}"
                  oninput={(e) => inp.onChange?.(e.currentTarget.value)}
                />
              {/if}
            {/each}
            {#each step.actions || [] as act}
              <button
                class="btn {act.primary ? 'primary' : ''}"
                style={act.danger ? "border-color: var(--red-border); color: var(--red);" : ""}
                disabled={Boolean(act.disabled)}
                title={act.title}
                onclick={act.onClick}
              >{act.label}</button>
            {/each}
          </div>
        </div>
      {/each}
    </div>
  {/if}
</div>

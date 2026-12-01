<script>
  let { platform } = $props();
</script>

<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"
  class="shrink-0" aria-hidden="true" focusable="false">
  {#if platform === "rpi"}
    <g stroke="var(--green)">
      <rect x="2" y="4" width="19" height="16" rx="3" />
      <path d="M5 7h7" stroke-dasharray="1 2" />
      <rect x="7" y="10" width="6" height="6" rx="1" fill="var(--green-soft)" />
    </g>
    <path d="M17 7h5v4h-5z M17 13h5v4h-5z" fill="var(--bg-elev)" />
  {:else if platform === "hyperv"}
    <path d="m2 5 8-1v8H2zm10-1.3L22 2v10H12zM2 14h8v6l-8-1zm10 0h10v8l-10-1.7z"
      fill="var(--accent-text)" stroke="none" />
  {:else if platform === "virtualbox"}
    <g stroke="var(--accent-text)">
      <path d="m12 2 9 5v10l-9 5-9-5V7z" />
      <path d="m3 7 9 5 9-5m-9 5v10M7.5 4.5l9 5" />
    </g>
  {:else if platform === "vmware"}
    <rect x="2.5" y="4" width="12" height="11" rx="2" stroke="var(--accent-text)" />
    <rect x="9.5" y="10" width="12" height="11" rx="2" stroke="var(--purple)" fill="var(--bg-elev)" />
  {:else if platform === "proxmox"}
    <path d="m2 4 5 0 6 7-3 3zm9 12 3-3 8 8h-6z" fill="var(--text-muted)" stroke="none" />
    <path d="M2 21 17 4h5L7 21z" fill="var(--amber)" stroke="none" />
  {:else if platform === "libvirt"}
    <g stroke="var(--purple)">
      <rect x="5.5" y="5.5" width="13" height="13" rx="3" />
      <path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3" />
      <path d="m10 9 5 3-5 3z" fill="var(--purple)" stroke="none" />
    </g>
  {:else if platform === "offline"}
    <rect x="2" y="4" width="20" height="16" rx="3" />
    <path d="m6 9 3 3-3 3m6 0h5" />
  {:else}
    <rect x="3" y="4" width="18" height="16" rx="3" />
    <path d="M3 12h18m-14-4h1m-1 8h1" />
  {/if}
</svg>

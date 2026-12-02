<script>
  import { extractInterfaces, platformLabel } from "./format.js";

  let {
    recipe = "",
    hosts = {},
    targets = {},
    statusMap = {},
    selectedTargetName = null,
    onOpenDetail,
    onRunAction,
    onOpenTerminal,
    onOpenWizard
  } = $props();

  let viewportSize = $state({ width: 0, height: 0 });
  let manualZoom = $state(null);
  let viewport;
  let panX = $state(0);
  let panY = $state(0);
  let drag = $state(null);

  function startPan(event) {
    if (event.button !== 2) return;
    event.preventDefault();
    viewport.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, x: event.clientX - panX, y: event.clientY - panY };
  }

  function movePan(event) {
    if (drag?.id !== event.pointerId) return;
    if (!(event.buttons & 2)) {
      endPan(event);
      return;
    }
    panX = event.clientX - drag.x;
    panY = event.clientY - drag.y;
  }

  function endPan(event) {
    if (drag?.id !== event.pointerId) return;
    drag = null;
    if (viewport.hasPointerCapture(event.pointerId)) viewport.releasePointerCapture(event.pointerId);
  }

  function resetView() {
    manualZoom = null;
    panX = panY = 0;
    viewport.scrollTo(0, 0);
  }
  let hideEmptyHosts = $state(true);
  let inspected = $state(null); // { kind: "host" | "target", id: string }

  const NODE_W = 196;
  const NODE_H = 68;
  const COL_GAP = 24;

  let layout = $derived.by(() => {
    const targetEntries = Object.entries(targets)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([name, t]) => ({ name, ...t }));

    const groups = [];
    for (const [hostName, hostInfo] of Object.entries(hosts).sort(([a], [b]) => a.localeCompare(b))) {
      const children = targetEntries.filter((t) => !t.offline && t.backend !== "rpi" && t.host === hostName);
      if (hideEmptyHosts && children.length === 0) continue;
      groups.push({
        id: hostName,
        kind: "host",
        label: hostName,
        sub: `${hostInfo.backend} · ${hostInfo.endpoint}`,
        transport: hostInfo.transport || "ssh",
        info: hostInfo,
        children
      });
    }

    const rpiChildren = targetEntries.filter((t) => t.backend === "rpi");
    if (rpiChildren.length > 0) {
      groups.push({
        id: "__rpi__",
        kind: "virtual",
        label: "Raspberry Pi 5",
        sub: "physical hardware · SSH",
        transport: "ssh",
        info: { backend: "rpi", transport: "ssh", endpoint: "LAN / direct" },
        children: rpiChildren
      });
    }

    const offlineChildren = targetEntries.filter((t) => t.offline);
    if (offlineChildren.length > 0) {
      groups.push({
        id: "__offline__",
        kind: "virtual",
        label: "Offline / Direct SSH",
        sub: "unmanaged hypervisor",
        transport: "ssh",
        info: { backend: "offline", transport: "ssh", endpoint: "direct SSH" },
        children: offlineChildren
      });
    }

    // Compute X coordinates so every parent sits centered over its children.
    let cursorX = 0;
    const hostNodes = [];
    const targetNodes = [];
    const edges = [];

    for (const g of groups) {
      const spanCount = Math.max(1, g.children.length);
      const groupWidth = spanCount * NODE_W + (spanCount - 1) * COL_GAP;
      const hostX = cursorX + (groupWidth - NODE_W) / 2;
      const hostY = 140;
      hostNodes.push({ ...g, x: hostX, y: hostY });

      g.children.forEach((child, idx) => {
        const tx = cursorX + idx * (NODE_W + COL_GAP);
        const ty = 276;
        targetNodes.push({ ...child, x: tx, y: ty, parentId: g.id });
        edges.push({
          fromX: hostX + NODE_W / 2,
          fromY: hostY + NODE_H,
          toX: tx + NODE_W / 2,
          toY: ty,
          dashed: g.transport !== "local"
        });
      });

      cursorX += groupWidth + 40;
    }

    const rowWidth = hostNodes.length ? cursorX - 40 : 0;
    const controller = {
      x: (rowWidth - 240) / 2,
      y: 0,
      w: 240,
      h: 58
    };

    const topEdges = hostNodes.map((h) => ({
      fromX: controller.x + controller.w / 2,
      fromY: controller.y + controller.h,
      toX: h.x + NODE_W / 2,
      toY: h.y,
      dashed: h.transport !== "local"
    }));

    return {
      left: Math.min(0, controller.x),
      width: Math.max(rowWidth, controller.w),
      height: targetNodes.length ? 276 + NODE_H : hostNodes.length ? 140 + NODE_H : controller.h,
      controller,
      hostNodes,
      targetNodes,
      topEdges,
      edges
    };
  });

  let fitZoom = $derived(Math.min(1.5, viewportSize.width / layout.width, viewportSize.height / layout.height));
  let zoom = $derived(manualZoom ?? fitZoom);

  function statusColor(name) {
    const st = statusMap[name]?.state;
    if (st === "running") return "var(--green)";
    if (st === "error") return "var(--red)";
    return "var(--text-dim)";
  }

  function curvePath(e) {
    const midY = (e.fromY + e.toY) / 2;
    return `M ${e.fromX} ${e.fromY} C ${e.fromX} ${midY}, ${e.toX} ${midY}, ${e.toX} ${e.toY}`;
  }

  let activeInspect = $derived.by(() => {
    if (inspected) return inspected;
    if (selectedTargetName && targets[selectedTargetName]) {
      return { kind: "target", id: selectedTargetName };
    }
    return null;
  });

  let inspectedTarget = $derived(
    activeInspect?.kind === "target" ? targets[activeInspect.id] || null : null
  );
  let inspectedHost = $derived(
    activeInspect?.kind === "host" ? layout.hostNodes.find((h) => h.id === activeInspect.id) || null : null
  );

  function targetOpAvailable(target, op) {
    const ops = target?.operations;
    if (!Array.isArray(ops)) return true;
    return ops.includes(op);
  }
</script>

<div class="flex-1 grid grid-cols-1 grid-rows-[minmax(0,58%)_minmax(0,42%)] xl:grid-rows-1 xl:grid-cols-[1fr_340px] min-h-0 overflow-hidden">
  <!-- Canvas -->
  <div class="flex flex-col min-h-0 overflow-hidden" style="background: var(--bg);">
    <div class="px-4 py-2.5 border-b flex items-center justify-between gap-3 flex-wrap" style="background: var(--bg-elev); border-color: var(--border);">
      <div class="flex items-center gap-3 flex-wrap">
        <span class="font-semibold text-xs">Infrastructure Topology</span>
        <label class="inline-flex items-center gap-1.5 text-xs cursor-pointer" style="color: var(--text-muted);">
          <input type="checkbox" bind:checked={hideEmptyHosts} />
          <span>Hide empty hosts</span>
        </label>
      </div>
      <div class="flex items-center gap-1.5">
        <button class="btn sm ghost" aria-label="Zoom out" onclick={() => (manualZoom = Math.max(Math.min(fitZoom, 0.6), zoom - 0.1))}>−</button>
        <span class="mono text-xs w-11 text-center" style="color: var(--text-muted);">{Math.round(zoom * 100)}%</span>
        <button class="btn sm ghost" aria-label="Zoom in" onclick={() => (manualZoom = Math.min(1.5, zoom + 0.1))}>+</button>
        <button class="btn sm" onclick={resetView}>Reset</button>
      </div>
    </div>

    <div
      class="flex flex-1 min-h-0 overflow-auto p-4"
      bind:contentRect={viewportSize}
      bind:this={viewport}
      style:cursor={drag ? "grabbing" : undefined}
      onpointerdown={startPan}
      onpointermove={movePan}
      onpointerup={endPan}
      onpointercancel={endPan}
      onlostpointercapture={endPan}
      oncontextmenu={(event) => event.preventDefault()}
    >
      <svg
        width={layout.width * zoom}
        height={layout.height * zoom}
        viewBox="{layout.left} 0 {layout.width} {layout.height}"
        class="block flex-none m-auto overflow-visible select-none"
        style:transform={`translate(${panX}px, ${panY}px)`}
      >
        <!-- Edges: Controller -> Hosts -->
        {#each layout.topEdges as e}
          <path
            d={curvePath(e)}
            fill="none"
            stroke="var(--border-strong)"
            stroke-width="1.5"
            stroke-dasharray={e.dashed ? "5 4" : undefined}
          />
        {/each}

        <!-- Edges: Hosts -> Targets -->
        {#each layout.edges as e}
          <path
            d={curvePath(e)}
            fill="none"
            stroke="var(--border-strong)"
            stroke-width="1.5"
            stroke-dasharray={e.dashed ? "4 4" : undefined}
          />
        {/each}

        <!-- Controller Node -->
        <g transform="translate({layout.controller.x}, {layout.controller.y})">
          <rect
            width={layout.controller.w}
            height={layout.controller.h}
            rx="10"
            fill="var(--bg-panel)"
            stroke="var(--accent)"
            stroke-width="1.5"
          />
          <text x="14" y="24" fill="var(--text)" font-size="13" font-weight="650">NixBerry Controller</text>
          <text x="14" y="42" fill="var(--text-muted)" font-size="11" font-family="var(--mono)">
            {Object.keys(hosts).length} hosts · {Object.keys(targets).length} targets
          </text>
        </g>

        <!-- Host Nodes -->
        {#each layout.hostNodes as h}
          {@const selected = activeInspect?.kind === "host" && activeInspect.id === h.id}
          <g
            transform="translate({h.x}, {h.y})"
            class="cursor-pointer"
            role="button"
            tabindex="0"
            onclick={() => (inspected = { kind: "host", id: h.id })}
            onkeydown={(e) => { if (e.key === "Enter" || e.key === " ") inspected = { kind: "host", id: h.id }; }}
          >
            <title>{h.label} — {h.sub} ({h.transport})</title>
            <rect
              width={NODE_W}
              height={NODE_H}
              rx="8"
              fill={selected ? "var(--bg-active)" : "var(--bg-elev)"}
              stroke={selected ? "var(--accent)" : "var(--border-strong)"}
              stroke-width={selected ? "2" : "1"}
            />
            <text x="12" y="24" fill="var(--text)" font-size="12.5" font-weight="600">{h.label}</text>
            <text x="12" y="42" fill="var(--text-muted)" font-size="10.8" font-family="var(--mono)">
              {h.sub.length > 26 ? h.sub.slice(0, 25) + "…" : h.sub}
            </text>
            <text x="12" y="57" fill="var(--text-dim)" font-size="10.5">
              {h.transport} · {h.children.length} targets
            </text>
          </g>
        {/each}

        <!-- Target Nodes -->
        {#each layout.targetNodes as t}
          {@const selected = activeInspect?.kind === "target" && activeInspect.id === t.name}
          {@const st = statusMap[t.name]}
          {@const encrypted = (t.security?.mode || "none") !== "none"}
          <g
            transform="translate({t.x}, {t.y})"
            class="cursor-pointer"
            role="button"
            tabindex="0"
            onclick={() => (inspected = { kind: "target", id: t.name })}
            onkeydown={(e) => { if (e.key === "Enter" || e.key === " ") inspected = { kind: "target", id: t.name }; }}
          >
            <title>{t.name} ({st?.addresses?.[0] || st?.state || "—"}) · {t.configuration || "default"}{encrypted ? " · LUKS" : ""}</title>
            <rect
              width={NODE_W}
              height={NODE_H}
              rx="8"
              fill={selected ? "var(--bg-active)" : "var(--bg-panel)"}
              stroke={selected ? "var(--accent)" : "var(--border)"}
              stroke-width={selected ? "2" : "1"}
            />
            <circle cx="16" cy="21" r="4.5" fill={statusColor(t.name)} />
            <text x="27" y="25" fill="var(--text)" font-size="12.5" font-weight="600">
              {t.name.length > 20 ? t.name.slice(0, 19) + "…" : t.name}
            </text>
            <text x="12" y="43" fill="var(--text-muted)" font-size="10.8" font-family="var(--mono)">
              {st?.addresses?.[0] || st?.state || "—"}
            </text>
            <text x="12" y="58" fill="var(--accent-text)" font-size="10.5" font-family="var(--mono)">
              {t.configuration || "default"}{encrypted ? " · LUKS" : ""}
            </text>
          </g>
        {/each}
      </svg>
    </div>
  </div>

  <!-- Right Inspector -->
  <aside class="border-t xl:border-t-0 xl:border-l p-4 overflow-y-auto flex flex-col gap-3" style="background: var(--bg-elev); border-color: var(--border);">
    {#if inspectedTarget}
      {@const name = activeInspect.id}
      {@const st = statusMap[name]}
      <div>
        <div class="text-[11px] uppercase tracking-wider font-semibold mb-1" style="color: var(--text-dim);">Target Inspector</div>
        <div class="flex items-center gap-2 flex-wrap">
          <h2 class="m-0 text-base font-semibold break-all">{name}</h2>
          <span class="pill {st?.state === 'running' ? 'green' : (st?.state === 'error' ? 'red' : '')}">{st?.state || "unknown"}</span>
          <span class="pill accent">{inspectedTarget.configuration || "default"}</span>
        </div>
        <div class="mono text-xs mt-1" style="color: var(--text-muted);">{platformLabel(inspectedTarget)}</div>
      </div>

      <div class="card flex flex-col gap-1.5 text-xs">
        <div><span style="color: var(--text-dim);">Host:</span> <span class="mono break-all">{inspectedTarget.host || "unmanaged"}</span></div>
        <div><span style="color: var(--text-dim);">IP:</span> <span class="mono break-all">{st?.addresses?.join(", ") || "—"}</span></div>
        <div><span style="color: var(--text-dim);">Filesystem:</span> <span class="mono">{inspectedTarget.rootFilesystem || "ext4"}</span></div>
        <div><span style="color: var(--text-dim);">Security:</span> <span class="mono">{inspectedTarget.security?.mode || "none"}</span></div>
      </div>

      <div class="card">
        <div class="font-semibold text-xs mb-2">Network Interfaces</div>
        {#each extractInterfaces(inspectedTarget) as nic}
          <div class="text-xs py-1 border-b last:border-b-0" style="border-color: var(--border);">
            <div class="flex justify-between">
              <strong>{nic.name}</strong>
              <span class="pill" style="padding: 0 6px; font-size: 10.5px;">{nic.mode}</span>
            </div>
            <div class="mono text-[11px] mt-0.5 break-all" style="color: var(--text-muted);">{nic.address} · {nic.mac}</div>
          </div>
        {/each}
      </div>

      <div class="flex flex-col gap-1.5">
        <button class="btn primary justify-center" onclick={() => onOpenDetail?.(name)}>Open target details</button>
        <div class="grid grid-cols-2 gap-1.5">
          <button class="btn justify-center" disabled={!targetOpAvailable(inspectedTarget, "ssh")} onclick={() => onOpenTerminal?.(name, "ssh")}>SSH terminal</button>
          <button class="btn justify-center" disabled={!targetOpAvailable(inspectedTarget, "status")} onclick={() => onRunAction?.(name, "status")}>Status</button>
          <button class="btn justify-center" disabled={!targetOpAvailable(inspectedTarget, "doctor")} onclick={() => onRunAction?.(name, "doctor")}>Doctor</button>
          <button class="btn justify-center" disabled={!targetOpAvailable(inspectedTarget, "verify")} onclick={() => onRunAction?.(name, "verify")}>Verify</button>
        </div>
      </div>
    {:else if inspectedHost}
      <div>
        <div class="text-[11px] uppercase tracking-wider font-semibold mb-1" style="color: var(--text-dim);">Host Inspector</div>
        <h2 class="m-0 text-base font-semibold break-all">{inspectedHost.label}</h2>
        <div class="mono text-xs mt-1 break-all" style="color: var(--text-muted);">{inspectedHost.sub}</div>
      </div>
      <div class="card flex flex-col gap-1.5 text-xs">
        <div><span style="color: var(--text-dim);">Backend:</span> <span class="mono">{inspectedHost.info.backend}</span></div>
        <div><span style="color: var(--text-dim);">Transport:</span> <span class="mono">{inspectedHost.transport}</span></div>
        <div><span style="color: var(--text-dim);">Endpoint:</span> <span class="mono break-all">{inspectedHost.info.endpoint}</span></div>
        {#if inspectedHost.info.network}
          <div><span style="color: var(--text-dim);">Network / Bridge:</span> <span class="mono break-all">{inspectedHost.info.network}</span></div>
        {/if}
      </div>
      {#if inspectedHost.children.length}
        <div class="card">
          <div class="font-semibold text-xs mb-2">Attached targets ({inspectedHost.children.length})</div>
          {#each inspectedHost.children as child}
            <button
              class="w-full text-left px-2 py-1.5 rounded-md mb-1 border flex items-center justify-between cursor-pointer"
              style="background: var(--bg); border-color: var(--border); color: var(--text);"
              onclick={() => (inspected = { kind: "target", id: child.name })}
            >
              <span class="mono text-xs">{child.name}</span>
              <span class="text-[11px]" style="color: var(--text-muted);">{statusMap[child.name]?.state || "—"}</span>
            </button>
          {/each}
        </div>
      {/if}
      {#if inspectedHost.kind === "host"}
        <button class="btn primary justify-center" onclick={() => onOpenWizard?.()}>+ New VM (Wizard)</button>
      {/if}
    {:else}
      <div class="text-xs" style="color: var(--text-muted);">
        Click any host or target in the topology map to inspect details and quick actions.
      </div>
    {/if}
  </aside>
</div>

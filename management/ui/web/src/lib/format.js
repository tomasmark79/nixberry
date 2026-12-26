export const PLATFORM_LABELS = {
  rpi: "Raspberry Pi 5",
  libvirt: "QEMU/KVM (libvirt)",
  proxmox: "Proxmox VE",
  hyperv: "Hyper-V",
  virtualbox: "VirtualBox",
  vmware: "VMware Workstation"
};

export function platformLabel(target) {
  if (target?.offline) return `Offline · ${PLATFORM_LABELS[target.backend] || target.backend}`;
  return PLATFORM_LABELS[target?.backend] || target?.backend || "unknown";
}

export function groupLabel(target) {
  if (target?.offline) return "Offline / Direct SSH";
  return PLATFORM_LABELS[target?.backend] || target?.backend || "Other";
}

export function formatBytes(value) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  let num = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  for (const unit of ["B", "KiB", "MiB", "GiB", "TiB"]) {
    if (num < 1024 || unit === "TiB") {
      return `${sign}${num.toFixed(unit === "B" ? 0 : 1)} ${unit}`;
    }
    num /= 1024;
  }
  return `${value} B`;
}

export function formatDelta(value) {
  if (value === null || value === undefined) return "—";
  if (value === 0) return "0 B";
  return (value > 0 ? "+" : "") + formatBytes(value);
}

const pragueDateTimeFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/Prague",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZoneName: "short"
});

export function formatTimestamp(timestamp) {
  if (!timestamp) return "—";
  const date = new Date(typeof timestamp === "number" ? timestamp * 1000 : timestamp);
  if (Number.isNaN(date.getTime())) return String(timestamp);
  const parts = Object.fromEntries(
    pragueDateTimeFormatter.formatToParts(date).map((part) => [part.type, part.value])
  );
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute} ${parts.timeZoneName}`;
}

export function extractInterfaces(target) {
  if (!target?.spec) return [];
  if (target.backend === "rpi") {
    const net = target.spec.network;
    if (net?.interfaces) {
      const primary = net.primary;
      const recovery = net.recoveryInterface || primary;
      return Object.entries(net.interfaces)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([name, cfg]) => ({
          name,
          mac: cfg.mac || "—",
          mode: cfg.mode || "static",
          address: cfg.address || "—",
          gateway: cfg.gateway || "—",
          role: name === primary ? (name === recovery ? "Primary / Recovery" : "Primary") : (name === recovery ? "Recovery" : "")
        }));
    }
    return [{
      name: "primary",
      mac: target.spec.mac || "—",
      mode: "static",
      address: target.spec.address || "—",
      gateway: target.spec.gateway || "—",
      role: "Legacy RPi"
    }];
  }
  const adapters = target.spec.networkAdapters || [];
  if (adapters.length) {
    const net = target.network || {};
    return adapters.map((adapter, idx) => {
      const cfg = idx === 0 ? net : (net.interfaces?.[adapter.name] || {});
      return {
        name: adapter.name,
        mac: adapter.mac || "—",
        mode: cfg.mode || (idx === 0 ? "dhcp" : "disabled"),
        address: cfg.address || "—",
        gateway: cfg.gateway || "—",
        role: idx === 0 ? "Primary" : "Secondary"
      };
    });
  }
  const net = target.network || { mode: "dhcp" };
  return [{
    name: "primary",
    mac: target.spec.mac || "—",
    mode: net.mode || "dhcp",
    address: net.address || "—",
    gateway: net.gateway || "—",
    role: target.offline ? "Direct SSH" : "Primary"
  }];
}

// Curated NixBerry appliance presets, services, and packages for the static web generator.

export const BACKEND_META = {
  rpi: {
    label: "Raspberry Pi 5",
    short: "RPi 5",
    kind: "rpi",
    arch: "aarch64-linux",
    artifact: "Recovery SD image (.img)",
    desc: "Physical Raspberry Pi 5 with SSD installation, optional LUKS + remote initrd SSH unlock.",
  },
  libvirt: {
    label: "QEMU / KVM (libvirt)",
    short: "libvirt",
    kind: "vm",
    arch: "x86_64-linux",
    artifact: "qcow2 disk image or ISO",
    desc: "Native Linux KVM virtualization using qcow2 images or clean ISO installs.",
  },
  proxmox: {
    label: "Proxmox VE",
    short: "Proxmox",
    kind: "vm",
    arch: "x86_64-linux",
    artifact: "qcow2 disk image or ISO",
    desc: "Homelab and server virtualization on Proxmox VE with QEMU guest agent.",
  },
  virtualbox: {
    label: "VirtualBox",
    short: "VirtualBox",
    kind: "vm",
    arch: "x86_64-linux",
    artifact: "VDI disk image or ISO",
    desc: "Portable desktop VMs with VirtualBox guest additions.",
  },
  vmware: {
    label: "VMware Workstation",
    short: "VMware",
    kind: "vm",
    arch: "x86_64-linux",
    artifact: "VMDK disk image or ISO",
    desc: "Portable monolithicSparse VMDK images with open-vm-tools.",
  },
  hyperv: {
    label: "Hyper-V",
    short: "Hyper-V",
    kind: "vm",
    arch: "x86_64-linux",
    artifact: "VHDX disk image or ISO",
    desc: "Windows Hyper-V dynamic VHDX images with hv_vmbus/hv_storvsc support.",
  },
};

export const BUILTIN_ROLES = [
  {
    id: "default",
    label: "Minimal Server",
    desc: "Clean NixOS base with SSH, console tools (EMCX, HSTR, htop, btop, fastfetch) and zram/swap.",
  },
  {
    id: "router",
    label: "Router / Gateway",
    desc: "NAT router role with firewall, DHCP/DNS foundations and network diagnostics.",
  },
  {
    id: "retrogaming",
    label: "Retro Gaming",
    desc: "RetroArch / DOSBox Pure gaming appliance ready for Raspberry Pi 5 or desktop VM.",
  },
  {
    id: "lab-network",
    label: "Network Lab",
    desc: "Network inspection and packet analysis toolkit (tcpdump, nmap, wireguard-tools, etc.).",
  },
  {
    id: "lab-security",
    label: "Security Lab",
    desc: "Security auditing and hardening utilities on top of the minimal NixBerry base.",
  },
  {
    id: "lab-reverse",
    label: "Reverse Engineering Lab",
    desc: "Binary inspection and reverse engineering toolchain on top of the NixBerry base.",
  },
];

export const SERVICE_BLOCKS = [
  {
    id: "nginx",
    label: "Nginx",
    category: "Web",
    ports: [80, 443],
    nix: [
      "services.nginx.enable = true;",
    ],
  },
  {
    id: "docker",
    label: "Docker",
    category: "Containers",
    ports: [],
    nix: [
      "virtualisation.docker.enable = true;",
    ],
  },
  {
    id: "tailscale",
    label: "Tailscale VPN",
    category: "Networking",
    ports: [],
    nix: [
      "services.tailscale.enable = true;",
    ],
  },
  {
    id: "postgresql",
    label: "PostgreSQL",
    category: "Data",
    ports: [],
    nix: [
      "services.postgresql.enable = true;",
    ],
  },
];

export const PACKAGE_BLOCKS = [
  { id: "curl", label: "curl", group: "Core" },
  { id: "wget", label: "wget", group: "Core" },
  { id: "tmux", label: "tmux", group: "Core" },
  { id: "vim", label: "vim", group: "Core" },
  { id: "neovim", label: "neovim", group: "Core" },
];

export function createDefaultTarget(overrides = {}) {
  return {
    name: "vm-node",
    backend: "proxmox",
    role: "default",
    rootFilesystem: "ext4",
    deploymentMethod: "image",
    luks: false,
    luksPort: 2222,
    memoryMiB: 2048,
    vcpus: 2,
    diskGiB: 32,
    mac: "52:54:00:aa:10:01",
    networkMode: "dhcp",
    address: "192.168.1.50/24",
    gateway: "192.168.1.1",
    dns: "1.1.1.1, 9.9.9.9",
    services: [],
    packages: [],
    extraPorts: "",
    ...overrides,
  };
}

# `nixon-rpi` — Raspberry Pi 5 XFCE development workstation

A declarative Raspberry Pi 5 workstation configuration for NixBerry, tuned for 4 GiB RAM and 4K @ 60 Hz displays with both local HDMI and always-on remote RDP access.

## Module layout

- [default.nix](default.nix) — entry point importing `modules/common.nix` and the modules below; enables `auto-optimise-store` and weekly `nix.gc` (`--delete-older-than 14d`).
- [memory.nix](memory.nix) — memory pressure tuning for 4 GiB RAM: 4 GiB `zstd` ZRAM (`priority = 100`), 16 GiB swapfile (`/swap/swapfile` on Btrfs, `/swapfile` on ext4; `priority = 10`), ZRAM-oriented `sysctl` (`vm.swappiness = 150`, `vm.page-cluster = 0`), and `earlyoom` (used instead of `systemd-oomd`, because RPi5 disables memory cgroups via `cgroup_disable=memory`).
- [user.nix](user.nix) — primary desktop account `tomas` (`wheel`, `video`, `render`, `audio`, `input`, `dialout`), `bashInteractive`, SSH key from `nixberry.rpi.adminKeyFile`, passwordless `sudo`, and `initialPassword = "tomas"` for first login.
- [desktop.nix](desktop.nix) — LightDM + XFCE desktop over X11, RPi5 VC4/V3D GPU with `dtoverlay=vc4-kms-v3d` + `dtparam=cma-384`, Broadcom Vulkan ICD pinning (`VK_ICD_FILENAMES`), PipeWire audio with Bluetooth enhancements, `blueman`, `gvfs`, `tumbler`, US/Czech QWERTY keyboard (`Alt+Shift`), fonts, and XFCE panel plugins (`whiskermenu`, `pulseaudio`, `clipman`, `screenshooter`). Keeps networking under NixBerry's `systemd-networkd` (`networking.networkmanager.enable = false`).
- [remote-desktop.nix](remote-desktop.nix) — always-on `xrdp` on TCP/UDP port `3389` launching `startxfce4` with audio redirection, restricted in the firewall to local LAN (`192.168.79.0/24`) and home WireGuard VPN (`10.99.99.0/24`). Port `3390` is also permitted for those subnets.
- [applications.nix](applications.nix) — Firefox (`gfx.webrender.all = true`), Chromium (wrapped with `--ignore-gpu-blocklist --enable-gpu-rasterization --enable-zero-copy`), Visual Studio Code (`aarch64-linux`, scoped `allowUnfreePredicate`), Neovim, KeePassXC, `emcx`, `hstr`, `direnv` + `nix-direnv`, `nix-ld`, `xclip`, and core CLI/Git tools.
- [development.nix](development.nix) — Nix (`nixd`, `nixfmt`, `nil`, `statix`), Node.js 24 (`nodejs_24`, `eslint`), Python 3 (`aiohttp`, `beautifulsoup4`, `pip`, `pyserial`, `requests`, `tkinter`, `virtualenv`), C/C++ (`gcc`, `clang`, `clang-tools`, `gdb`, `cmake`, `ninja`, `gnumake`, `meson`, `pkg-config`, `ccache`, `gettext`, `autoconf`, `glib.dev`), Rust (`rustc`, `cargo`), OpenJDK 17 (`JAVA_HOME`), `bubblewrap`, and `bc`.

## Usage notes

### Selection and deployment
Select `configuration = "nixon-rpi";` in the target's local RPi declaration under `machines/rpi/` and apply via NixBerry:

```bash
nixberry diff <target>
nixberry update <target> --apply
```

### 4K display scaling in XFCE
Avoid `Settings -> Display -> Scale` (`xrandr --scale`), which forces framebuffer rescaling on the RPi5 V3D GPU and degrades responsiveness. Keep display scale at `1x` and increase readability via:
- `Settings -> Appearance -> Fonts -> Custom DPI setting` (e.g. `144` for 150% on a 32" 4K monitor)
- `Window Manager -> Style -> Default-xhdpi`
- Panel row height in `Panel Preferences` (uncheck `Lock panel` first to move the panel to the bottom edge)

### Remote RDP access
`xrdp` works without an attached monitor and when no local session is logged in. It uses TLS rather than NLA, so FreeRDP clients (including `outsource`) must pass `/sec:tls`:

```bash
xfreerdp3 /v:<target-ip> /u:tomas /sec:tls +dynamic-resolution /sound +clipboard /cert:tofu
```

NixOS persists the self-signed `xrdp` TLS certificate in `/etc/xrdp/cert.pem` and `/etc/xrdp/key.pem` across reboots.

## Known platform limitations (`aarch64-linux` on RPi5)

- Hardware video decoding on RPi5 is limited to HEVC; VP9/AV1/H.264 playback in browsers is CPU-decoded.
- `x86_64`-only desktop applications (such as Google Chrome, Spotify, Wine, or VMware) are not available on `aarch64-linux`.
- Do not enable `NetworkManager` alongside NixBerry's `systemd-networkd` target networking without adjusting the platform networking ownership.

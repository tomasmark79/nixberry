# Development toolchains and language runtimes for the Raspberry Pi 5 workstation.
{ pkgs, ... }:
{
  environment.variables.JAVA_HOME = "${pkgs.openjdk17}";

  environment.systemPackages = with pkgs; [
    # Nix tooling.
    nixd
    nixfmt
    nil
    statix

    # JavaScript / Node.js.
    nodejs_24
    eslint

    # Python runtime and common libraries.
    (python3.withPackages (
      ps: with ps; [
        aiohttp
        beautifulsoup4
        pip
        pyserial
        requests
        tkinter
        virtualenv
      ]
    ))

    # C / C++ toolchain.
    gcc
    clang
    clang-tools
    gdb
    cmake
    ninja
    gnumake
    meson
    pkg-config
    ccache
    gettext
    autoconf
    glib.dev

    # Rust toolchain.
    rustc
    cargo

    # Java & sandboxing helpers.
    openjdk17
    bubblewrap
    bc
  ];
}

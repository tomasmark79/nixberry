# External NixBerry Recipe

This template uses [NixBerry](https://github.com/tomasmark79/nixberry) as a flake input
via `nixberry.lib.mkRecipe`.

## Quick start

1. Replace the placeholder SSH public key in `flake.nix` (`adminKeys` or `adminKeyFile`).
2. Inspect the declared inventory:

```sh
nix run .#nixberry -- list
```

3. Build the VM disk image or installer ISO for `vm-demo-web`:

```sh
nix build .#nixberryImages.vm-demo-web
nix build .#nixberryInstallers.vm-demo-web
```

4. Launch the local web UI:

```sh
nix run .#nixberry-ui
```

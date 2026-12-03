# NixBerry Studio (`web/`)

Zero-dependency static web generator that creates ready-to-build external
NixBerry flake recipes (`nixberry.lib.mkRecipe`) directly in the browser.

## Preview locally

```sh
python3 -m http.server -d web 8080
```

Then open <http://localhost:8080>.

## Refresh metadata from NixBerry

```sh
./web/sync-metadata.sh
```

## Run tests

Includes validation checks, ZIP archive integrity checks, and end-to-end
`nix eval` verification of all generated starter presets:

```sh
node --test web/tests/generator.test.mjs
```

## Hosting

Because `web/` uses standard ES modules with no build step or backend, it can
be published directly as a static site (for example via GitHub Pages or
Cloudflare Pages).

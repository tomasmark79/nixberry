{ pkgs }:
let
  backend = import ../with-locales.nix {
    inherit pkgs;
    source = pkgs.lib.fileset.toSource {
      root = ../.;
      fileset = pkgs.lib.fileset.unions [
        ../deployment/messages.py
        ./server.py
      ];
    };
  };
  webDist = pkgs.buildNpmPackage {
    pname = "nixberry-ui-web";
    version = pkgs.lib.removeSuffix "\n" (builtins.readFile ../../VERSION);
    src = pkgs.lib.fileset.toSource {
      root = ./web;
      fileset = pkgs.lib.fileset.unions [
        ./web/package.json
        ./web/package-lock.json
        ./web/vite.config.js
        ./web/index.html
        ./web/src
      ];
    };
    npmDepsHash = "sha256-4syisI5VkPKY3J4cm/wceEd+MUAXfu3z07HOyWxbK9Y=";
    installPhase = ''
      runHook preInstall
      mkdir -p "$out"
      cp -r dist/* "$out/"
      runHook postInstall
    '';
  };
in
pkgs.writeShellApplication {
  name = "nixberry-ui";
  runtimeInputs = [ pkgs.python3 ];
  text = ''
    export PYTHONPATH=${backend}/deployment:${backend}
    export NIXBERRY_LOCALES=${backend}/locales
    export NIXBERRY_UI_DIST=${webDist}
    exec python3 ${backend}/ui/server.py "$@"
  '';
}

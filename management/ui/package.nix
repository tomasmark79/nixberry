{ pkgs }:
let
  version = pkgs.lib.removeSuffix "\n" (builtins.readFile ../../VERSION);
  backend = import ../with-locales.nix {
    inherit pkgs;
    source = pkgs.runCommand "nixberry-ui-backend-src" { } ''
      mkdir -p "$out"
      cp ${../deployment/messages.py} "$out/messages.py"
      cp ${./cli_builders.py} "$out/cli_builders.py"
      cp ${./sessions.py} "$out/sessions.py"
      cp ${./server.py} "$out/server.py"
    '';
  };
  webDist = pkgs.buildNpmPackage {
    pname = "nixberry-ui-web";
    inherit version;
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
    npmDepsHash = "sha256-PVL/eFsGS7lhXwNw6jLoj7nsz3TSoF81cM1xFKfwGA8=";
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
  runtimeInputs = [
    pkgs.python3
    pkgs.nix
  ];
  text = ''
    export PYTHONPATH=${backend}
    export NIXBERRY_VERSION=${pkgs.lib.escapeShellArg version}
    export NIXBERRY_UI_DIST=${webDist}
    exec python3 ${backend}/server.py "$@"
  '';
}

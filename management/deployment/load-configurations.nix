# Load named NixOS configuration modules from directories and inline overrides.
{
  directories ? [ ],
  extraModules ? { },
}:
let
  loadDirectory =
    directory:
    let
      entries = builtins.readDir directory;
      files = builtins.filter (
        file:
        (entries.${file} == "regular" && builtins.match "[a-z][a-z0-9-]*\\.nix" file != null)
        || (
          (entries.${file} == "directory" || entries.${file} == "symlink")
          && builtins.match "[a-z][a-z0-9-]*" file != null
          && builtins.pathExists (directory + "/${file}/default.nix")
          && (builtins.readDir (directory + "/${file}"))."default.nix" == "regular"
        )
      ) (builtins.attrNames entries);
      definitions = map (file: {
        name =
          if entries.${file} != "regular" then
            file
          else
            builtins.substring 0 (builtins.stringLength file - 4) file;
        value = directory + "/${file}";
      }) files;
      loaded = builtins.listToAttrs definitions;
    in
    assert
      builtins.length definitions == builtins.length (builtins.attrNames loaded)
      || throw "The configuration has both a file and a directory; keep only one definition.";
    loaded;
  directoryModules = builtins.foldl' (acc: dir: acc // loadDirectory dir) { } directories;
  validExtraName =
    name:
    builtins.match "[a-z][a-z0-9-]*" name != null
    || throw "Invalid configuration name '${name}': use lowercase letters, digits and hyphens, starting with a letter.";
  validatedExtra =
    assert builtins.isAttrs extraModules || throw "configurations must be a path or an attribute set.";
    assert builtins.all validExtraName (builtins.attrNames extraModules);
    extraModules;
  modules = directoryModules // validatedExtra;
in
{
  inherit modules;
  select =
    target:
    let
      name = target.configuration or "default";
    in
    if builtins.isString name && builtins.hasAttr name modules then
      name
    else
      throw "Unknown configuration. Available configurations: ${builtins.concatStringsSep ", " (builtins.attrNames modules)}.";
}

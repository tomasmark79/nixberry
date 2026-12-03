# Normalize administrator SSH public keys from optional keyFile and inline keys.
{ lib }:
let
  cleanLines = builtins.filter (line: line != "" && !(lib.hasPrefix "#" line));
in
{
  resolve =
    {
      adminKeyFile ? null,
      adminKeys ? [ ],
    }:
    let
      fromFile =
        if adminKeyFile == null then
          [ ]
        else
          cleanLines (lib.splitString "\n" (lib.fileContents adminKeyFile));
      inline = cleanLines adminKeys;
    in
    fromFile ++ inline;
}

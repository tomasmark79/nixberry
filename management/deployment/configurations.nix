# Configurations are ordinary NixOS modules; listing them does not evaluate systems.
import ./load-configurations.nix {
  directories = [ ../../configurations ];
}

# Shared CLI and direct-tool discovery without building media.
{ pkgs, spec }:
let
  networks = pkgs.lib.unique (
    map (adapter: adapter.network) (spec.networkAdapters or [ { network = spec.network; } ])
  );
in
pkgs.writeShellApplication {
  name = "nixberry-libvirt-probe";
  runtimeInputs = [
    pkgs.libvirt
    pkgs.jq
  ];
  text = ''
    export LC_ALL=C
    json_output=0
    for arg in "$@"; do
      case "$arg" in
        --json) json_output=1 ;;
        *) printf 'Unknown option: %s\n' "$arg" >&2; exit 2 ;;
      esac
    done
    if (( json_output )); then
      names=$(virsh --connect ${pkgs.lib.escapeShellArg spec.uri} list --all --name | sed '/^$/d')
      domains_json=$(printf '%s\n' "$names" | jq -R . | jq -s 'map(select(length > 0))')
      pool_info=$(virsh --connect ${pkgs.lib.escapeShellArg spec.uri} pool-info ${pkgs.lib.escapeShellArg spec.storagePool})
      networks_json='{}'
      ${pkgs.lib.concatMapStringsSep "\n" (network: ''
        net_info=$(virsh --connect ${pkgs.lib.escapeShellArg spec.uri} net-info ${pkgs.lib.escapeShellArg network})
        networks_json=$(jq --arg name ${pkgs.lib.escapeShellArg network} --arg info "$net_info" '. + {($name): $info}' <<< "$networks_json")
      '') networks}
      vm_json='null'
      while IFS= read -r name; do
        if [[ "$name" == ${pkgs.lib.escapeShellArg spec.name} ]]; then
          dom_info=$(virsh --connect ${pkgs.lib.escapeShellArg spec.uri} dominfo "$name")
          leases=$(virsh --connect ${pkgs.lib.escapeShellArg spec.uri} domifaddr "$name" --source lease)
          vm_json=$(jq -n --arg name "$name" --arg dominfo "$dom_info" --arg leases "$leases" \
            '{name: $name, dominfo: $dominfo, leases: $leases}')
        fi
      done <<< "$names"
      jq -n \
        --arg uri ${pkgs.lib.escapeShellArg spec.uri} \
        --arg pool ${pkgs.lib.escapeShellArg spec.storagePool} \
        --arg poolInfo "$pool_info" \
        --argjson domains "$domains_json" \
        --argjson networks "$networks_json" \
        --argjson vm "$vm_json" \
        '{backend: "libvirt", uri: $uri, storagePool: $pool, poolInfo: $poolInfo, networks: $networks, domains: $domains, vm: $vm}'
      exit 0
    fi
    virsh --connect ${pkgs.lib.escapeShellArg spec.uri} list --all
    virsh --connect ${pkgs.lib.escapeShellArg spec.uri} pool-info ${pkgs.lib.escapeShellArg spec.storagePool}
    ${pkgs.lib.concatMapStringsSep "\n" (network:
      "virsh --connect ${pkgs.lib.escapeShellArg spec.uri} net-info ${pkgs.lib.escapeShellArg network}")
      networks}
    names=$(virsh --connect ${pkgs.lib.escapeShellArg spec.uri} list --all --name)
    while IFS= read -r name; do
      if [[ "$name" == ${pkgs.lib.escapeShellArg spec.name} ]]; then
        virsh --connect ${pkgs.lib.escapeShellArg spec.uri} dominfo "$name"
        virsh --connect ${pkgs.lib.escapeShellArg spec.uri} domifaddr "$name" --source lease
      fi
    done <<< "$names"
  '';
}

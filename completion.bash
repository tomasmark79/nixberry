# Source this file; resolve the recipe independently of the working directory.
_nixberry_completion_recipe=${BASH_SOURCE[0]}
if [[ $_nixberry_completion_recipe == */* ]]; then
    _nixberry_completion_recipe=${_nixberry_completion_recipe%/*}
else
    _nixberry_completion_recipe=.
fi
_nixberry_completion_recipe=$(cd -- "$_nixberry_completion_recipe" && pwd -P)
source "$_nixberry_completion_recipe/management/deployment/shell-path.sh"

_nixberry_complete() {
    local current=${COMP_WORDS[COMP_CWORD]} action= target= word file name backup_source= backup_access=
    local skip_value=0 i
    local recipe
    COMPREPLY=()
    recipe=$(_nixberry_recipe_dir "${NIXBERRY_DEFAULT_RECIPE:-$_nixberry_completion_recipe}" 2>/dev/null) || return 0
    local -a actions=(
        list show status ssh probe plan create install provision reset
        new-libvirt-vm new-hyperv-vm new-proxmox-vm new-virtualbox-vm new-vmware-vm
        reproduce verify update diff diffg export doctor cleanup prepare-image unlock ui
        snapshot snapshots snapshot-remove snapshot-resume
        backup backups verify-backup restore recover-source backup-prune backup-schedule
        backup-check backup-monitor
        backup-stage
    )
    local -a options=(--help --version)
    local -A used=()

    # Skip option values; offer no local completions after an SSH command separator.
    for ((i = 1; i < COMP_CWORD; i++)); do
        word=${COMP_WORDS[i]}
        if ((skip_value)); then
            skip_value=0
            continue
        fi
        case $word in
            --) return 0 ;;
            --from) backup_source=${COMP_WORDS[i+1]-}; used[$word]=1; skip_value=1; continue ;;
            --backup-access) backup_access=${COMP_WORDS[i+1]-}; used[$word]=1; skip_value=1; continue ;;
            --backup-access=*) backup_access=${word#*=}; used[--backup-access]=1; continue ;;
            --host|--ssh|--output|--address|--local-disk|--artifact-root|--method|--configuration|--security|--filesystem|--key-file|--initrd-key-file|--snapshot|--max-age-seconds|--port|--recipe|--token-file)
                used[$word]=1; skip_value=1; continue ;;
            -*) used[${word%%=*}]=1; continue ;;
        esac
        if [[ -z $action ]]; then
            action=$word
            [[ $action == new-*-vm ]] && action=${action%-vm}
        elif [[ -z $target ]]; then
            target=$word
        else
            return 0
        fi
    done
    if ((skip_value)); then
        if [[ $word == --host && $action == new-* && -f $recipe/hosts.nix ]]; then
            local hosts_file=$recipe/hosts.nix
            [[ -f $recipe/hosts.local.nix ]] && hosts_file=$recipe/hosts.local.nix
            local backend=${action#new-} line host=
            local host_pattern='^[[:space:]]*([a-z][a-z0-9-]*)[[:space:]]*=[[:space:]]*\{'
            local backend_pattern='^[[:space:]]*backend[[:space:]]*=[[:space:]]*"([a-z]+)"[[:space:]]*;'
            # Read host declarations directly, without Nix or network access.
            while IFS= read -r line || [[ -n $line ]]; do
                if [[ $line =~ $host_pattern ]]; then
                    host=${BASH_REMATCH[1]}
                    line=${line#*\{}
                fi
                if [[ -n $host && $line =~ $backend_pattern ]]; then
                    if [[ ${BASH_REMATCH[1]} == "$backend" && $host == "$current"* ]]; then
                        COMPREPLY+=("$host")
                    fi
                    host=
                fi
            done < "$hosts_file"
        elif [[ $word == --filesystem ]]; then
            for name in ext4 btrfs; do
                [[ $name == "$current"* ]] && COMPREPLY+=("$name")
            done
        elif [[ $word == --security ]]; then
            for name in none luks confidential; do
                [[ $name == "$current"* ]] && COMPREPLY+=("$name")
            done
        elif [[ $word == --method ]]; then
            for name in iso image; do
                [[ $name == "$current"* ]] && COMPREPLY+=("$name")
            done
        elif [[ $word == --from ]]; then
            while IFS= read -r name || [[ -n $name ]]; do
                [[ -n $name && $name == "$current"* ]] && COMPREPLY+=("$name")
            done < <(NIXBERRY_COMPLETION_ACTION=backups NIXBERRY_COMPLETION_DIRECT=0 \
                nix eval --offline --impure --raw --option allow-import-from-derivation false \
                --file "$recipe/management/deployment/completion-targets.nix" 2>/dev/null)
        elif [[ $word == --snapshot && $action != snapshot-remove && -z $backup_access ]]; then
            while IFS= read -r name || [[ -n $name ]]; do
                [[ -n $name && $name == "$current"* ]] && COMPREPLY+=("$name")
            done < <(NIXBERRY_COMPLETION_SOURCE="${backup_source:-$target}" \
                nix eval --offline --impure --raw --option allow-import-from-derivation false \
                --file "$recipe/management/deployment/completion-snapshots.nix" 2>/dev/null)
        elif [[ $word == --output ]]; then
            mapfile -t COMPREPLY < <(compgen -d -- "$current")
        elif [[ $word == --key-file || $word == --initrd-key-file || $word == --local-disk || $word == --backup-access ]]; then
            mapfile -t COMPREPLY < <(compgen -f -- "$current")
        elif [[ $word == --configuration ]]; then
            local -A configurations=()
            for file in "$recipe"/configurations/*.nix "$recipe"/configurations/*/default.nix; do
                [[ -f $file && ! -L $file ]] || continue
                name=${file##*/}
                if [[ $file == "$recipe"/configurations/*/default.nix ]]; then
                    file=${file%/default.nix}
                    name=${file##*/}
                else
                    name=${name%.nix}
                fi
                [[ $name =~ ^[a-z][a-z0-9-]*$ && $name == "$current"* && ! ${configurations[$name]-} ]] || continue
                configurations[$name]=1
                COMPREPLY+=("$name")
            done
        fi
        return 0
    fi
    if [[ $current == -* ]]; then
        case $action in
            backups|verify-backup|recover-source|restore|backup-check) options+=(--backup-access) ;;
        esac
        case $action in
            list|show|status|probe|plan|reset|verify|update|diff|diffg|new-*|export|doctor|cleanup|prepare-image|snapshot|snapshots|snapshot-remove|snapshot-resume|backup|backups|verify-backup|restore|recover-source|backup-prune|backup-schedule|backup-check|backup-monitor|backup-stage) options+=(--json) ;;
        esac
        case $action in
            update|create|install|provision|reset|reproduce|snapshot|snapshot-remove|snapshot-resume|backup|restore|recover-source|backup-prune|backup-check|backup-stage) options+=(--apply --dry-run) ;;
            new-*|plan|diff|diffg|export|prepare-image|unlock|snapshots|backups|verify-backup|backup-schedule|backup-monitor) options+=(--dry-run) ;;
        esac
        case $action in
            new-*|show|plan|create|install|provision|reproduce|export) options+=(--method) ;;
        esac
        case $action in
            new-*) options+=(--host --offline --configuration --security --filesystem) ;;
            snapshot-remove) options+=(--host --ssh --snapshot) ;;
            update|ssh|verify|status|doctor|diff|diffg|snapshot|snapshots|snapshot-resume|backup|backup-stage|backup-prune) options+=(--host --ssh) ;;
            backup-check) options+=(--host --ssh --max-age-seconds) ;;
            export) options+=(--output) ;;
            recover-source) options+=(--output --snapshot) ;;
            backup-schedule) options+=(--output) ;;
            backup-monitor) options+=(--output) ;;
            verify-backup) options+=(--snapshot) ;;
            restore) options+=(--from --snapshot) ;;
            prepare-image) options+=(--output --key-file) ;;
            unlock) options+=(--address) ;;
            cleanup) options+=(--artifact-root) ;;
            ui) options+=(--port --no-open --recipe --token-file) ;;
        esac
        if [[ $action == plan || $action == reproduce ]] && [[ -n $target ]] &&
            [[ -f $recipe/machines/rpi/$target.nix ]]; then
            options+=(--address --erase-existing)
            options+=(--key-file --initrd-key-file --local-disk)
        fi
        for word in "${options[@]}"; do
            [[ $word == --method && -n $target && -f $recipe/machines/rpi/$target.nix ]] && continue
            # Only image roots are repeatable; do not offer mutually exclusive options.
            [[ $word != --artifact-root && ${used[$word]-} ]] && continue
            case $word in
                --local-disk) [[ ${used[--address]-} || ${used[--key-file]-} || ${used[--initrd-key-file]-} ]] && continue ;;
                --address|--key-file|--initrd-key-file) [[ ${used[--local-disk]-} ]] && continue ;;
                --apply) [[ ${used[--dry-run]-} ]] && continue ;;
                --dry-run) [[ ${used[--apply]-} ]] && continue ;;
                --host) [[ ${used[--ssh]-} || ${used[--offline]-} ]] && continue ;;
                --offline) [[ ${used[--host]-} ]] && continue ;;
                --ssh) [[ ${used[--host]-} ]] && continue ;;
            esac
            [[ $word == "$current"* ]] && COMPREPLY+=("$word")
        done
        return 0
    fi

    [[ -n $target ]] && return 0

    if [[ -z $action ]]; then
        for word in "${actions[@]}"; do
            [[ $word == "$current"* ]] && COMPREPLY+=("$word")
        done
    else
        case $action in
            new-*|ui) return 0 ;;
        esac
        case $action in
            list|show|export|status|doctor) ;;
            *)
                # Read capabilities through Nix rather than parsing declarations with regex.
                # Without Nix or with invalid declarations in a NixBerry checkout, do not guess capabilities.
                # External mkRecipe flakes (no completion-targets.nix) fall through to machines/.
                if [[ -f $recipe/management/deployment/completion-targets.nix ]]; then
                    command -v nix >/dev/null 2>&1 || return 0
                    local direct=0
                    [[ ${used[--host]-} || ${used[--ssh]-} ]] && direct=1
                    while IFS= read -r name || [[ -n $name ]]; do
                        [[ -n $name && $name == "$current"* ]] && COMPREPLY+=("$name")
                    done < <(NIXBERRY_COMPLETION_ACTION="$action" NIXBERRY_COMPLETION_DIRECT="$direct" \
                        nix eval --offline --impure --raw --option allow-import-from-derivation false \
                        --file "$recipe/management/deployment/completion-targets.nix" 2>/dev/null)
                    return 0
                fi ;;
        esac
        # Only regular declarations, matching Nix loaders; never cache this inventory.
        for file in "$recipe"/machines/vm/*.nix "$recipe"/machines/rpi/*.nix; do
            [[ -f $file && ! -L $file ]] || continue
            name=${file##*/}
            [[ $name == default.nix ]] && continue
            name=${name%.nix}
            [[ $name == "$current"* ]] && COMPREPLY+=("$name")
        done
    fi
    return 0
}

complete -F _nixberry_complete nixberry

# Complete aliases as real CLI commands, including their implicit arguments.
_nixberry_complete_shortcut() {
    local -a original_words=("${COMP_WORDS[@]}") prefix=(nixberry)
    local original_cword=$COMP_CWORD
    case ${original_words[0]} in
        nvdiffberry) prefix+=(diff) ;;
        nvdiffberryg) prefix+=(diffg) ;;
        nixrebuildberry) prefix+=(update --apply) ;;
        nixberry-switch) prefix+=(update nixberry --apply) ;;
        nixberryedit)
            COMPREPLY=()
            ((original_cword == 1)) || return 0
            if [[ ${original_words[original_cword]} == -* ]]; then
                [[ --help == "${original_words[original_cword]}"* ]] && COMPREPLY=(--help)
                return 0
            fi
            prefix+=(show) ;;
        *) return 0 ;;
    esac
    local -a COMP_WORDS=("${prefix[@]}" "${original_words[@]:1}")
    local COMP_CWORD=$((original_cword + ${#prefix[@]} - 1))
    _nixberry_complete
}

complete -F _nixberry_complete_shortcut nvdiffberry nvdiffberryg nixrebuildberry nixberry-switch nixberryedit
complete -W '--help' nixberrycfg

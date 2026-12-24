# Source after runtime-settings.sh has detected the machine's memory.
if [[ "${BB_LOW_MEMORY:-0}" == 1 || "${SOTC_RAM_PROFILE:-auto}" == conservative ]]; then
    export BB_GC_BUDGET_CAP_MB="${BB_GC_BUDGET_CAP_MB:-5120}"
fi
export SOTC_TEX_GATHER="${SOTC_TEX_GATHER:-0}"

# Apply only after the launcher has validated the guard and writeback records.
sotc_surface_parameters() {
    local entries
    unset SOTC_WRITEBACK_CAPTURE_ENTRIES SOTC_WRITEBACK_ACTIVE SOTC_SURFACE_CONSTANT_AUDIT
    unset SOTC_SURFACE_ORIGINAL_CONSTANT_SLOT
    case "${SOTC_PARAMETER_BINDING:-}" in
        '') return 0 ;;
        original|snapshot) ;;
        *) echo 'Choose original or snapshot for SOTC_PARAMETER_BINDING.' >&2; return 24 ;;
    esac
    if [[ "${SOTC_SURFACE_MODE:-}" != both || "${SOTC_SURFACE_INPUTS:-}" != '11:90:12;12:91:12;14:256:0' ]]; then
        echo 'Parameter capture requires paired outputs and the reviewed input layout.' >&2
        return 24
    fi
    entries=$(python3 tools/surface_writeback.py --capture-entries) || return 24
    export SOTC_WRITEBACK_CAPTURE_ENTRIES="$entries" SOTC_WRITEBACK_ACTIVE=1
    export SOTC_SURFACE_CONSTANT_AUDIT=1 SOTC_FRAGMENT_GATHER=1 SOTC_GEOMETRY_MARK=1
    export SOTC_PARAMETER_BINDING SOTC_SURFACE_INPUTS
    if [[ "$SOTC_PARAMETER_BINDING" == original ]]; then
        export SOTC_SURFACE_ORIGINAL_CONSTANT_SLOT=14
    fi
    unset BB_IMAGE_SYNC_LOG BB_IMAGE_UPLOAD_HASH_STATS
    export BB_IMAGE_UPLOAD_BASELINE=0
    printf 'Sampled parameter binding %s\n' "$SOTC_PARAMETER_BINDING"
}

# Use the same renderer and archive policy across runs. Only 22g requests
# the per-command submission journal and per-encoder Metal signal markers.
sotc_idol_profile() {
    case "${SOTC_IDOL_PROFILE:-}" in
        '') return 0 ;;
        22g) export SOTC_GPU_SUBMIT_TRACE=1 SOTC_GPU_ENCODER_PROGRESS=1 ;;
        22h|22i|22j) export SOTC_GPU_SUBMIT_TRACE=0 SOTC_GPU_ENCODER_PROGRESS=0 ;;
        *) echo 'Choose 22g, 22h, 22i or 22j for SOTC_IDOL_PROFILE.' >&2; return 24 ;;
    esac
    if [[ "$SOTC_IDOL_PROFILE" == 22i || "$SOTC_IDOL_PROFILE" == 22j ]]; then
        export SOTC_TEXTURE_OVERLAP=1
    fi
    if [[ "$SOTC_IDOL_PROFILE" == 22j ]]; then
        export BB_HONEST_FLIPS=1 BB_HONEST_LABELS=1 BB_MEM_SEMAPHORE_ORDER=1
        export SOTC_ORDERED_RELEASES=1 BB_PIPELINE_CACHE=1 SOTC_ORDERED_RECIPES=1
    fi
    export SOTC_IDOL_PROFILE SOTC_IDOL_TRACE=1 SOTC_ISOLATE_COMPUTE=1
    export SOTC_LINEAR_VOLUME=1 SOTC_POOL_REGIONS=1 SOTC_ARCHIVE_WRITE_SECONDS=600
    export SOTC_FINITE_TRACE=1 SOTC_GPU_WATCHDOG_SECONDS=120 SOTC_SUPERVISOR_HEARTBEAT=1
    printf 'Temple profile %s, archive interval 600 s, GPU progress markers %s\n' \
        "$SOTC_IDOL_PROFILE" "$SOTC_GPU_ENCODER_PROGRESS"
}

#!/bin/bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
sotc_root="$PWD"
export SOTC_GAME_ROOT="${1:-${SOTC_GAME_ROOT:-$sotc_root/game/CUSA08809/SotC-PC/Game/CUSA08809}}"
sotc_modules="${SOTC_SYSTEM_MODULE_ROOT:-$SOTC_GAME_ROOT/../sys_modules}"
[[ -f work/sotc-arm64 && -f work/gpu-build-994846bb7bb5/libbbgpu.dylib ]] || { echo 'Run bash build.sh first.' >&2; exit 1; }
python3 tools/prepare_game.py
python3 tools/prepare_linked_arm64.py --system-gesture-module "$sotc_modules/libSceSystemGesture.sprx" --ngs2-module "$sotc_modules/libSceNgs2.sprx" --out work/sotc-graphics-arm64
mkdir -p work logs
sotc_state=$(mktemp -d "$sotc_root/work/game-state-XXXXXX")
source tools/runtime-settings.sh
source tools/reference-render-settings.sh
sotc_idol_profile
if [[ "${SOTC_ISOLATE_COMPUTE:-0}" == 1 ]]; then export SOTC_TEMPLE=1; fi
if [[ "${SOTC_TEMPLE:-0}" == 1 ]]; then
    export SOTC_GEOMETRY_MARK=1 SOTC_ENCODER_TIMES=1 SOTC_METAL_TIMING=1
    export BB_IMAGE_SYNC_LOG=1 BB_IMAGE_ALIAS_PROBE=1
    if [[ -n "${SOTC_IDOL_PROFILE:-}" ]]; then unset BB_IMAGE_SYNC_LOG BB_IMAGE_UPLOAD_HASH_STATS; fi
fi
if [[ "${SOTC_SAVE_TRIAL:-0}" == 1 ]]; then
    if ! python3 -c 'import json, sys; sys.exit(json.load(open("work/host-build.json"))["options"].get("SOTC_SAVE_TRIAL") != "1")'; then
        echo 'Rebuild with SOTC_SAVE_TRIAL=1 bash build.sh' >&2
        exit 1
    fi
    export SOTC_SAVE_ROOT="$sotc_root/work/saves-local" SOTC_SAVE_TRACE=1 BB_SAVE_TRACE=1
    [[ ! -L "$SOTC_SAVE_ROOT" ]] || { echo 'Refusing redirected save root.' >&2; exit 1; }
    mkdir -p -m 700 "$SOTC_SAVE_ROOT"
fi
if [[ "${SOTC_TEMPLE:-0}" == 1 || "${SOTC_SAVE_TRIAL:-0}" == 1 ]]; then
    export SOTC_SHADER_SEED="${SOTC_SHADER_SEED:-auto}"
fi
if [[ -n "${SOTC_SURFACE_MODE:-}" ]]; then
    export SOTC_SURFACE_MODE
    SOTC_FRAGMENT_WRITEBACK=$(python3 tools/surface_writeback.py)
    export SOTC_FRAGMENT_WRITEBACK SOTC_FRAGMENT_PROVENANCE=1
    export SOTC_SCATTER_GUARD_DIR="$sotc_state/scatter"
    mkdir -p "$SOTC_SCATTER_GUARD_DIR"
    printf 'Surface writeback mode %s\n' "$SOTC_SURFACE_MODE"
fi
sotc_surface_parameters
sotc_renderer="$sotc_root/work/gpu-build-994846bb7bb5/libbbgpu.dylib"
sotc_image="$sotc_root/work/sotc-graphics-arm64/boot-linked.bin"
if [[ "${SOTC_REUSE_SHADER_CACHE:-1}" == 1 ]]; then
    python3 tools/reuse_shader_cache.py --state "$sotc_state" --library "$sotc_renderer" --image "$sotc_image" \
        > "$sotc_state/cache-start.log"
    cat "$sotc_state/cache-start.log"
fi
export SOTC_DIAGNOSTIC_SECONDS="${SOTC_RUN_SECONDS:-180}" SOTC_GPU_UTILIZATION=1
sotc_log="$sotc_root/logs/game-$(date -u +%Y%m%dT%H%M%SZ).log"
if [[ "${SOTC_GEOMETRY_MARK:-0}" == 1 ]]; then
    export SOTC_ANIMATION_MARKS=1 BB_CAPTURE_DRAWS=1 BB_CAPTURE_DIR="$sotc_state/captures"
    mkdir -p "$BB_CAPTURE_DIR"
    sotc_log="$sotc_state/console.log"
    printf 'Private geometry diagnostics in %s\n' "$sotc_state"
fi
if [[ "${SOTC_SAVE_TRIAL:-0}" == 1 ]]; then
    sotc_log="$sotc_state/console.log"
    printf 'Private save diagnostics in %s\n' "$sotc_state"
fi
sotc_status=0
python3 tools/run_gpu_diagnostic.py --seconds "$SOTC_DIAGNOSTIC_SECONDS" --log "$sotc_log" --cooperative-stop -- "$sotc_root/work/sotc-arm64" "$sotc_image" --bootstrap --game-root "$SOTC_GAME_ROOT" --graphics-library "$sotc_renderer" || sotc_status=$?
if [[ "${SOTC_GEOMETRY_MARK:-0}" == 1 ]]; then
    python3 tools/analyze_geometry_marks.py "$sotc_state" || echo 'Geometry analysis incomplete.' >&2
fi
if [[ "${SOTC_TEMPLE:-0}" == 1 ]]; then
    python3 tools/analyze_texture_uploads.py "$sotc_state" "$sotc_status" || echo 'Texture analysis incomplete.' >&2
    python3 tools/analyze_metal_timing.py "$sotc_state" || echo 'Timing analysis incomplete.' >&2
fi
if [[ "${SOTC_SAVE_TRIAL:-0}" == 1 ]]; then
    python3 tools/analyze_savedata.py "$sotc_state" || echo 'Save analysis incomplete.' >&2
fi
if [[ -n "${SOTC_PARAMETER_BINDING:-}" ]]; then
    python3 tools/analyze_surface_inputs.py "$SOTC_SCATTER_GUARD_DIR" --output-slot 13 \
        --output "$sotc_state/surface-input-summary.json" || echo 'Surface analysis incomplete.' >&2
fi
if [[ -n "${SOTC_IDOL_PROFILE:-}" ]]; then
    python3 tools/analyze_temple_run.py "$sotc_state" "$sotc_status" || echo 'Temple analysis incomplete.' >&2
fi
if [[ "$sotc_status" != 0 ]]; then exit "$sotc_status"; fi
if [[ "${SOTC_REUSE_SHADER_CACHE:-1}" == 1 ]]; then
    python3 tools/reuse_shader_cache.py --state "$sotc_state" --complete
fi

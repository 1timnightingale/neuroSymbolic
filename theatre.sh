#!/usr/bin/env bash
# ==============================================================================
# The Creswell Grand Theatre — Neuro-Symbolic Microkernel Lifecycle Manager
# ==============================================================================
# Zero-footprint local runtime control for Apple Silicon (M5 Pro, Unified RAM).
# Enforces strict offline operation (HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1)
# using the project-local ./.venv virtual environment.
#
# Usage:
#   ./theatre.sh start    Start mlx_lm.server (127.0.0.1:8080) with KV cache
#   ./theatre.sh ui       Start local demo Web UI (127.0.0.1:8090) & ensure MLX is up
#   ./theatre.sh stop     Gracefully stop managed processes & release RAM
#   ./theatre.sh status   Show runtime state, PID, RSS memory & offline status
#   ./theatre.sh test     Reset data/theatre_ops.db and run pytest tests/
# ==============================================================================

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${ROOT_DIR}/.venv"
VENV_PYTHON="${VENV_DIR}/bin/python"
VENV_MLX_SERVER="${VENV_DIR}/bin/mlx_lm.server"
VENV_UVICORN="${VENV_DIR}/bin/uvicorn"
VENV_PYTEST="${VENV_DIR}/bin/pytest"

RUNTIME_DIR="${ROOT_DIR}/.runtime"
PIDS_FILE="${RUNTIME_DIR}/pids"
LOG_FILE="${RUNTIME_DIR}/mlx.log"
UI_LOG_FILE="${RUNTIME_DIR}/ui.log"
LOCK_FILE="${RUNTIME_DIR}/theatre.lock"
STATE_FILE="${RUNTIME_DIR}/state.env"

HOST="${THEATRE_HOST:-127.0.0.1}"
PORT="${THEATRE_PORT:-8080}"
UI_HOST="${THEATRE_UI_HOST:-127.0.0.1}"
UI_PORT="${THEATRE_UI_PORT:-8090}"
MODEL="${THEATRE_MODEL:-mlx-community/Qwen2.5-14B-Instruct-4bit}"
PROMPT_CACHE_SIZE="${THEATRE_PROMPT_CACHE_SIZE:-4}"
PROMPT_CACHE_BYTES="${THEATRE_PROMPT_CACHE_BYTES:-4294967296}"
MAX_TOKENS="${THEATRE_MAX_TOKENS:-2048}"
HEALTH_TIMEOUT_SECONDS="${THEATRE_HEALTH_TIMEOUT:-120}"
HEALTH_URL="http://${HOST}:${PORT}/v1/models"
UI_HEALTH_URL="http://${UI_HOST}:${UI_PORT}/api/status"

# Enforce zero outbound network calls for Hugging Face / Transformers
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export HF_DATASETS_OFFLINE=1
export NO_PROXY="127.0.0.1,localhost"

# ------------------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------------------

die() {
    echo "ERROR: $*" >&2
    exit 1
}

require_venv() {
    if [[ ! -d "${VENV_DIR}" || ! -x "${VENV_PYTHON}" ]]; then
        die "Virtual environment not found at ${VENV_DIR}. Create it first (python3 -m venv .venv)."
    fi
}

is_pid_running() {
    local pid="$1"
    [[ -n "${pid}" && "${pid}" =~ ^[0-9]+$ ]] && kill -0 "${pid}" 2>/dev/null
}

read_pids() {
    if [[ -f "${PIDS_FILE}" ]]; then
        awk '/^[0-9]+$/ { print $1 }' "${PIDS_FILE}"
    fi
}

get_live_pids() {
    local pid
    while IFS= read -r pid; do
        if is_pid_running "${pid}"; then
            echo "${pid}"
        fi
    done < <(read_pids)
}

format_kb_human() {
    local kb="${1:-0}"
    awk -v kb="${kb}" 'BEGIN {
        if (kb >= 1048576) {
            printf "%.2f GiB (%.0f MiB)", kb / 1048576.0, kb / 1024.0
        } else {
            printf "%.1f MiB", kb / 1024.0
        }
    }'
}

get_pid_rss_kb() {
    local pid="$1"
    local rss
    rss="$(ps -o rss= -p "${pid}" 2>/dev/null | tr -d '[:space:]' || true)"
    echo "${rss:-0}"
}

get_total_pids_rss_kb() {
    local total=0
    local pid rss
    for pid in "$@"; do
        rss="$(get_pid_rss_kb "${pid}")"
        total=$((total + rss))
    done
    echo "${total}"
}

get_macos_unified_mem_summary() {
    if ! command -v vm_stat >/dev/null 2>&1 || ! command -v sysctl >/dev/null 2>&1; then
        echo "Unavailable"
        return
    fi

    local total_bytes page_size
    total_bytes="$(sysctl -n hw.memsize 2>/dev/null || echo 0)"
    page_size="$(sysctl -n hw.pagesize 2>/dev/null || echo 16384)"

    vm_stat 2>/dev/null | awk -v total_bytes="${total_bytes}" -v page_size="${page_size}" '
        /Pages free:/              { gsub(/\./, "", $3); free = $3 }
        /Pages inactive:/          { gsub(/\./, "", $3); inactive = $3 }
        /Pages speculative:/       { gsub(/\./, "", $3); speculative = $3 }
        /Pages active:/            { gsub(/\./, "", $3); active = $3 }
        /Pages wired down:/        { gsub(/\./, "", $4); wired = $4 }
        /Pages occupied by compressor:/ { gsub(/\./, "", $5); compressed = $5 }
        END {
            total_gib = total_bytes / (1024 * 1024 * 1024)
            used_gib  = ((active + wired + compressed) * page_size) / (1024 * 1024 * 1024)
            avail_gib = ((free + inactive + speculative) * page_size) / (1024 * 1024 * 1024)
            printf "%.2f GiB used / %.2f GiB available (of %.0f GiB unified RAM)", used_gib, avail_gib, total_gib
        }
    '
}

compute_tier_a_policy_hash() {
    local files=()
    local f
    for f in "${ROOT_DIR}"/corpus/ontology/*.yaml "${ROOT_DIR}"/corpus/policies/*.md; do
        [[ -f "${f}" ]] && files+=("${f}")
    done
    if [[ ${#files[@]} -eq 0 ]]; then
        echo "none"
        return
    fi
    shasum -a 256 "${files[@]}" | shasum -a 256 | awk '{ print substr($1, 1, 16) }'
}

check_health_endpoint() {
    curl --silent --show-error --fail --max-time 2 --noproxy '*' "${HEALTH_URL}" >/dev/null 2>&1
}

check_ui_health_endpoint() {
    curl --silent --show-error --fail --max-time 2 --noproxy '*' "${UI_HEALTH_URL}" >/dev/null 2>&1
}

check_port_in_use() {
    local check_port="${1:-${PORT}}"
    if command -v lsof >/dev/null 2>&1; then
        lsof -nP -iTCP:"${check_port}" -sTCP:LISTEN >/dev/null 2>&1
    else
        return 1
    fi
}

verify_process_offline_env() {
    local pid="$1"
    local env_dump
    env_dump="$(ps eww -p "${pid}" 2>/dev/null || true)"
    if [[ "${env_dump}" == *"HF_HUB_OFFLINE=1"* && "${env_dump}" == *"TRANSFORMERS_OFFLINE=1"* ]]; then
        echo "CONFIRMED (HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1)"
    elif [[ -f "${STATE_FILE}" ]] && grep -q '^HF_HUB_OFFLINE=1$' "${STATE_FILE}" && grep -q '^TRANSFORMERS_OFFLINE=1$' "${STATE_FILE}"; then
        echo "ACTIVE (recorded in .runtime/state.env: HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1)"
    else
        echo "UNVERIFIED"
    fi
}

# ------------------------------------------------------------------------------
# Commands
# ------------------------------------------------------------------------------

cmd_start() {
    require_venv
    [[ -x "${VENV_MLX_SERVER}" ]] || die "mlx_lm.server not found at ${VENV_MLX_SERVER}. Install mlx-lm inside ./.venv."

    mkdir -p "${RUNTIME_DIR}"

    local live_pids=()
    while IFS= read -r pid; do
        [[ -n "${pid}" ]] && live_pids+=("${pid}")
    done < <(get_live_pids)

    if [[ ${#live_pids[@]} -gt 0 ]]; then
        if check_health_endpoint; then
            echo "The Creswell Grand Theatre microkernel is already running (PID: ${live_pids[*]})."
            cmd_status
            return 0
        else
            die "Existing process(es) (${live_pids[*]}) found in ${PIDS_FILE} but ${HEALTH_URL} is unresponsive. Run './theatre.sh stop' first."
        fi
    fi

    # Clean stale lock/pid artifacts from any prior ungraceful exit
    rm -f "${PIDS_FILE}" "${LOCK_FILE}" "${STATE_FILE}"

    if check_port_in_use; then
        die "Port ${PORT} on ${HOST} is already in use by another process. Free the port or set THEATRE_PORT."
    fi

    local policy_hash
    policy_hash="$(compute_tier_a_policy_hash)"

    echo "Starting The Creswell Grand Theatre microkernel (offline mode)..."
    echo "  Model:          ${MODEL}"
    echo "  Endpoint:       http://${HOST}:${PORT}"
    echo "  KV Cache:       ${PROMPT_CACHE_SIZE} slots ($(awk -v b="${PROMPT_CACHE_BYTES}" 'BEGIN { printf "%.1f GiB", b / 1073741824.0 }') cap)"
    echo "  Offline Mode:   HF_HUB_OFFLINE=${HF_HUB_OFFLINE}, TRANSFORMERS_OFFLINE=${TRANSFORMERS_OFFLINE}"
    echo "  Log File:       ${LOG_FILE}"

    : > "${LOG_FILE}"
    echo "$$" > "${LOCK_FILE}"

    nohup "${VENV_MLX_SERVER}" \
        --model "${MODEL}" \
        --host "${HOST}" \
        --port "${PORT}" \
        --prompt-cache-size "${PROMPT_CACHE_SIZE}" \
        --prompt-cache-bytes "${PROMPT_CACHE_BYTES}" \
        --temp 0.0 \
        --max-tokens "${MAX_TOKENS}" \
        --log-level INFO \
        > "${LOG_FILE}" 2>&1 < /dev/null &

    local server_pid=$!
    echo "${server_pid}" > "${PIDS_FILE}"
    echo "${server_pid}" > "${LOCK_FILE}"

    cat > "${STATE_FILE}" <<EOF
MLX_PID=${server_pid}
HOST=${HOST}
PORT=${PORT}
MODEL=${MODEL}
PROMPT_CACHE_SIZE=${PROMPT_CACHE_SIZE}
PROMPT_CACHE_BYTES=${PROMPT_CACHE_BYTES}
HF_HUB_OFFLINE=1
TRANSFORMERS_OFFLINE=1
TIER_A_POLICY_HASH=${policy_hash}
STARTED_AT=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
EOF

    printf "Waiting for %s " "${HEALTH_URL}"
    local elapsed=0
    while (( elapsed < HEALTH_TIMEOUT_SECONDS )); do
        if ! is_pid_running "${server_pid}"; then
            echo ""
            echo "ERROR: mlx_lm.server (PID ${server_pid}) exited unexpectedly during startup." >&2
            echo "--- Last 30 lines of ${LOG_FILE} ---" >&2
            tail -n 30 "${LOG_FILE}" >&2 || true
            rm -f "${PIDS_FILE}" "${LOCK_FILE}" "${STATE_FILE}"
            exit 1
        fi

        if check_health_endpoint; then
            echo " READY (${elapsed}s)"
            break
        fi

        printf "."
        sleep 1
        elapsed=$((elapsed + 1))
    done

    if (( elapsed >= HEALTH_TIMEOUT_SECONDS )); then
        echo ""
        echo "ERROR: Timed out after ${HEALTH_TIMEOUT_SECONDS}s waiting for ${HEALTH_URL}." >&2
        tail -n 30 "${LOG_FILE}" >&2 || true
        cmd_stop
        exit 1
    fi

    local rss_kb
    rss_kb="$(get_pid_rss_kb "${server_pid}")"

    echo ""
    echo "======================================================================"
    echo " The Creswell Grand Theatre — Microkernel Ready"
    echo "======================================================================"
    echo "  Status:          RUNNING (healthy)"
    echo "  PID:             ${server_pid}"
    echo "  Endpoint:        http://${HOST}:${PORT}/v1"
    echo "  Model:           ${MODEL}"
    echo "  KV Prefix Cache: Enabled (${PROMPT_CACHE_SIZE} slots, $(awk -v b="${PROMPT_CACHE_BYTES}" 'BEGIN { printf "%.1f GiB", b / 1073741824.0 }') budget)"
    echo "  Offline Mode:    $(verify_process_offline_env "${server_pid}")"
    echo "  Tier-A Hash:     ${policy_hash}"
    echo "  Process RSS:     $(format_kb_human "${rss_kb}")"
    if check_ui_health_endpoint; then
        echo "  Demo Web UI:     RUNNING (http://${UI_HOST}:${UI_PORT})"
    else
        echo "  Demo Web UI:     STOPPED"
    fi
    echo "  Unified Memory:  $(get_macos_unified_mem_summary)"
    echo "======================================================================"
}

cmd_ui() {
    require_venv
    [[ -x "${VENV_UVICORN}" ]] || die "uvicorn not found at ${VENV_UVICORN}. Install uvicorn inside ./.venv."

    mkdir -p "${RUNTIME_DIR}"

    # Ensure operational database exists
    if [[ ! -f "${ROOT_DIR}/data/theatre_ops.db" ]]; then
        "${VENV_PYTHON}" "${ROOT_DIR}/data/seed_db.py"
    fi

    # Ensure mlx_lm.server is running first
    if ! check_health_endpoint; then
        cmd_start
    fi

    if check_ui_health_endpoint; then
        echo "Demo Web UI is already running at http://${UI_HOST}:${UI_PORT}"
        return 0
    fi

    if check_port_in_use "${UI_PORT}"; then
        die "UI port ${UI_PORT} on ${UI_HOST} is already in use. Free the port or set THEATRE_UI_PORT."
    fi

    echo "Starting The Creswell Grand Theatre Demo UI on http://${UI_HOST}:${UI_PORT} ..."
    : > "${UI_LOG_FILE}"

    (
        cd "${ROOT_DIR}"
        nohup "${VENV_UVICORN}" ui.app:app \
            --host "${UI_HOST}" \
            --port "${UI_PORT}" \
            --log-level info \
            > "${UI_LOG_FILE}" 2>&1 < /dev/null &
        echo "$!" >> "${PIDS_FILE}"
    )

    local ui_pid
    ui_pid="$(tail -n 1 "${PIDS_FILE}")"

    printf "Waiting for %s " "${UI_HEALTH_URL}"
    local elapsed=0
    local ui_timeout=60
    while (( elapsed < ui_timeout )); do
        if ! is_pid_running "${ui_pid}"; then
            echo ""
            echo "ERROR: Demo UI (PID ${ui_pid}) exited unexpectedly during startup." >&2
            tail -n 30 "${UI_LOG_FILE}" >&2 || true
            exit 1
        fi
        if check_ui_health_endpoint; then
            echo " READY (${elapsed}s)"
            break
        fi
        printf "."
        sleep 1
        elapsed=$((elapsed + 1))
    done

    if (( elapsed >= ui_timeout )); then
        echo ""
        echo "ERROR: Timed out waiting for Demo UI at ${UI_HEALTH_URL}." >&2
        tail -n 30 "${UI_LOG_FILE}" >&2 || true
        exit 1
    fi

    echo ""
    echo "======================================================================"
    echo " The Creswell Grand Theatre — Demo Web UI Ready"
    echo "======================================================================"
    echo "  URL:             http://${UI_HOST}:${UI_PORT}"
    echo "  UI PID:          ${ui_pid} (tracked in ${PIDS_FILE})"
    echo "  UI Log:          ${UI_LOG_FILE}"
    echo "  Stop All:        ./theatre.sh stop"
    echo "======================================================================"
}

cmd_stop() {
    local pids=()
    local live_pids=()
    local pid

    while IFS= read -r pid; do
        [[ -n "${pid}" ]] && pids+=("${pid}")
    done < <(read_pids)

    for pid in "${pids[@]+"${pids[@]}"}"; do
        if is_pid_running "${pid}"; then
            live_pids+=("${pid}")
        fi
    done

    if [[ ${#live_pids[@]} -eq 0 ]]; then
        rm -f "${PIDS_FILE}" "${LOCK_FILE}" "${STATE_FILE}"
        echo "No running processes found in ${PIDS_FILE}. Runtime locks cleaned."
        echo "Unified Memory: $(get_macos_unified_mem_summary)"
        return 0
    fi

    local before_rss_kb
    before_rss_kb="$(get_total_pids_rss_kb "${live_pids[@]}")"

    echo "Stopping managed process(es): ${live_pids[*]} (holding $(format_kb_human "${before_rss_kb}") RSS)..."

    for pid in "${live_pids[@]}"; do
        pkill -TERM -P "${pid}" 2>/dev/null || true
        kill -TERM "${pid}" 2>/dev/null || true
    done

    local waited=0
    local max_wait=15
    while (( waited < max_wait )); do
        local still_alive=0
        for pid in "${live_pids[@]}"; do
            if is_pid_running "${pid}"; then
                still_alive=1
                break
            fi
        done
        if (( still_alive == 0 )); then
            break
        fi
        sleep 1
        waited=$((waited + 1))
    done

    for pid in "${live_pids[@]}"; do
        if is_pid_running "${pid}"; then
            echo "  PID ${pid} did not exit after ${max_wait}s; sending SIGKILL..."
            pkill -KILL -P "${pid}" 2>/dev/null || true
            kill -KILL "${pid}" 2>/dev/null || true
            sleep 1
        fi
    done

    rm -f "${PIDS_FILE}" "${LOCK_FILE}" "${STATE_FILE}"

    # Verify zero managed processes remain
    for pid in "${live_pids[@]}"; do
        if is_pid_running "${pid}"; then
            die "Failed to terminate PID ${pid}."
        fi
    done

    echo "All managed processes terminated and runtime locks removed."
    echo "  Released Process RSS: $(format_kb_human "${before_rss_kb}") returned to macOS"
    echo "  Unified Memory Now:   $(get_macos_unified_mem_summary)"
}

cmd_status() {
    local live_pids=()
    local pid
    while IFS= read -r pid; do
        [[ -n "${pid}" ]] && live_pids+=("${pid}")
    done < <(get_live_pids)

    local policy_hash
    policy_hash="$(compute_tier_a_policy_hash)"

    echo "======================================================================"
    echo " The Creswell Grand Theatre — Microkernel Status"
    echo "======================================================================"

    if [[ ${#live_pids[@]} -eq 0 ]]; then
        echo "  mlx_lm.server:   STOPPED"
        echo "  PID:             none"
        echo "  Process RSS:     0.0 MiB"
        echo "  Offline Mode:    ENFORCED BY SCRIPT (HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1)"
        echo "  Tier-A Hash:     ${policy_hash}"
        echo "  Unified Memory:  $(get_macos_unified_mem_summary)"
        echo "======================================================================"
        return 0
    fi

    local primary_pid="${live_pids[0]}"
    local total_rss_kb
    total_rss_kb="$(get_total_pids_rss_kb "${live_pids[@]}")"

    local health_state="UNREACHABLE"
    if check_health_endpoint; then
        health_state="HEALTHY (${HEALTH_URL})"
    fi

    local recorded_model="${MODEL}"
    local recorded_hash="${policy_hash}"
    if [[ -f "${STATE_FILE}" ]]; then
        recorded_model="$(awk -F= '/^MODEL=/{print $2}' "${STATE_FILE}" || echo "${MODEL}")"
        recorded_hash="$(awk -F= '/^TIER_A_POLICY_HASH=/{print $2}' "${STATE_FILE}" || echo "${policy_hash}")"
    fi

    echo "  mlx_lm.server:   RUNNING"
    echo "  Health Check:    ${health_state}"
    echo "  PID(s):          ${live_pids[*]}"
    echo "  Model:           ${recorded_model}"
    echo "  Process RSS:     $(format_kb_human "${total_rss_kb}")"
    echo "  Offline Mode:    $(verify_process_offline_env "${primary_pid}")"
    echo "  Tier-A Hash:     ${recorded_hash} (current: ${policy_hash})"
    if check_ui_health_endpoint; then
        echo "  Demo Web UI:     RUNNING (http://${UI_HOST}:${UI_PORT})"
    else
        echo "  Demo Web UI:     STOPPED"
    fi
    echo "  Unified Memory:  $(get_macos_unified_mem_summary)"
    echo "======================================================================"
}

cmd_ui() {
    require_venv
    [[ -x "${VENV_UVICORN}" ]] || die "uvicorn not found at ${VENV_UVICORN}. Install uvicorn inside ./.venv."

    mkdir -p "${RUNTIME_DIR}"

    # Ensure operational database exists
    if [[ ! -f "${ROOT_DIR}/data/theatre_ops.db" ]]; then
        "${VENV_PYTHON}" "${ROOT_DIR}/data/seed_db.py"
    fi

    # Ensure mlx_lm.server is running first
    if ! check_health_endpoint; then
        cmd_start
    fi

    if check_ui_health_endpoint; then
        echo "Demo Web UI is already running at http://${UI_HOST}:${UI_PORT}"
        return 0
    fi

    if check_port_in_use "${UI_PORT}"; then
        die "UI port ${UI_PORT} on ${UI_HOST} is already in use. Free the port or set THEATRE_UI_PORT."
    fi

    echo "Starting The Creswell Grand Theatre Demo UI on http://${UI_HOST}:${UI_PORT} ..."
    : > "${UI_LOG_FILE}"

    (
        cd "${ROOT_DIR}"
        nohup "${VENV_UVICORN}" ui.app:app \
            --host "${UI_HOST}" \
            --port "${UI_PORT}" \
            --log-level info \
            > "${UI_LOG_FILE}" 2>&1 < /dev/null &
        echo "$!" >> "${PIDS_FILE}"
    )

    local ui_pid
    ui_pid="$(tail -n 1 "${PIDS_FILE}")"

    printf "Waiting for %s " "${UI_HEALTH_URL}"
    local elapsed=0
    local ui_timeout=60
    while (( elapsed < ui_timeout )); do
        if ! is_pid_running "${ui_pid}"; then
            echo ""
            echo "ERROR: Demo UI (PID ${ui_pid}) exited unexpectedly during startup." >&2
            tail -n 30 "${UI_LOG_FILE}" >&2 || true
            exit 1
        fi
        if check_ui_health_endpoint; then
            echo " READY (${elapsed}s)"
            break
        fi
        printf "."
        sleep 1
        elapsed=$((elapsed + 1))
    done

    if (( elapsed >= ui_timeout )); then
        echo ""
        echo "ERROR: Timed out waiting for Demo UI at ${UI_HEALTH_URL}." >&2
        tail -n 30 "${UI_LOG_FILE}" >&2 || true
        exit 1
    fi

    echo ""
    echo "======================================================================"
    echo " The Creswell Grand Theatre — Demo Web UI Ready"
    echo "======================================================================"
    echo "  URL:             http://${UI_HOST}:${UI_PORT}"
    echo "  UI PID:          ${ui_pid} (tracked in ${PIDS_FILE})"
    echo "  UI Log:          ${UI_LOG_FILE}"
    echo "  Stop All:        ./theatre.sh stop"
    echo "======================================================================"
}

cmd_test() {
    require_venv
    [[ -x "${VENV_PYTEST}" ]] || die "pytest not found at ${VENV_PYTEST}. Install pytest inside ./.venv."

    echo "Resetting operational database (data/theatre_ops.db)..."
    "${VENV_PYTHON}" "${ROOT_DIR}/data/seed_db.py"

    if [[ ! -d "${ROOT_DIR}/tests" ]]; then
        die "Test directory ${ROOT_DIR}/tests does not exist yet."
    fi

    echo "Running air-gapped test suite (HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1)..."
    shift || true
    "${VENV_PYTEST}" "${ROOT_DIR}/tests/" "$@"
}

usage() {
    cat <<EOF
Usage: ./theatre.sh {start|ui|stop|status|test}

Commands:
  start    Start local mlx_lm.server on ${HOST}:${PORT} (offline, KV prefix cache enabled)
  ui       Start local demo Web UI on http://${UI_HOST}:${UI_PORT} (and ensure MLX is running)
  stop     Gracefully terminate all managed processes (MLX + UI), clean locks, release RAM
  status   Show mlx_lm.server & UI state, PIDs, RSS memory footprint, and offline status
  test     Reset data/theatre_ops.db via seed_db.py and run pytest tests/
EOF
}

main() {
    local cmd="${1:-}"
    case "${cmd}" in
        start)  cmd_start ;;
        ui)     cmd_ui ;;
        stop)   cmd_stop ;;
        status) cmd_status ;;
        test)   cmd_test "$@" ;;
        -h|--help|help|"")
            usage
            [[ -n "${cmd}" ]] && exit 0 || exit 1
            ;;
        *)
            echo "Unknown command: ${cmd}" >&2
            usage >&2
            exit 1
            ;;
    esac
}

main "$@"

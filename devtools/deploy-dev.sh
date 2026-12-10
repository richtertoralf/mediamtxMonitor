#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

readonly DEFAULT_TARGET="/opt/mediamtx-monitoring-backend"
readonly TARGET="${MEDIAMTX_MONITOR_INSTALL_DIR:-$DEFAULT_TARGET}"
readonly DEFAULT_SERVICE_DIR="/etc/systemd/system"
readonly SERVICE_DIR="${MEDIAMTX_MONITOR_SERVICE_DIR:-$DEFAULT_SERVICE_DIR}"

SERVICE_API="mediamtx-api"
SERVICE_COLLECTOR="mediamtx-collector"
SERVICE_SYSTEM="mediamtx-system"

readonly MONITOR_UNITS=(
    mediamtx-api.service
    mediamtx-collector.service
    mediamtx-system.service
)

DRY_RUN=0

if [[ "${1:-}" == "--dry-run" ]]; then
    DRY_RUN=1
elif [[ $# -gt 0 ]]; then
    echo "Verwendung:"
    echo "  $0"
    echo "  $0 --dry-run"
    exit 2
fi


# ------------------------------------------------------------
# Voraussetzungen
# ------------------------------------------------------------

if [[ ! -d "${TARGET}" ]]; then
    echo "Fehler: Entwicklungsinstallation nicht gefunden:"
    echo "  ${TARGET}"
    echo
    echo "Zuerst install.sh ausführen."
    exit 1
fi

if ! command -v rsync >/dev/null 2>&1; then
    echo "Fehler: rsync ist nicht installiert."
    echo "Einmalig installieren mit:"
    echo "  sudo apt install rsync"
    exit 1
fi

for path in \
    "${REPO_DIR}/bin" \
    "${REPO_DIR}/static" \
    "${REPO_DIR}/config/collector.yaml" \
    "${REPO_DIR}/VERSION" \
    "${REPO_DIR}/systemd/mediamtx-api.service" \
    "${REPO_DIR}/systemd/mediamtx-collector.service" \
    "${REPO_DIR}/systemd/mediamtx-system.service"
do
    [[ -e "${path}" ]] || {
        echo "Fehler: Repository-Datei fehlt:"
        echo "  ${path}"
        exit 1
    }
done


# ------------------------------------------------------------
# Vergleich
# ------------------------------------------------------------

compare_dir() {
    local source="$1"
    local destination="$2"

    rsync \
        -rlcni \
        --delete \
        --exclude='__pycache__/' \
        --exclude='*.pyc' \
        "${source}/" \
        "${destination}/"
}

compare_file() {
    local source="$1"
    local destination="$2"
    local name="${3:-$(basename "${source}")}"

    if [[ ! -f "${destination}" ]]; then
        echo ">f+++++++++ ${name}"
    elif ! cmp -s "${source}" "${destination}"; then
        echo ">fc........ ${name}"
    fi
}

# REVISION im Format von mediamtx-monitor: Commit, Branch und lokale
# Änderungen des Checkouts. --version zeigt damit den tatsächlich
# installierten Stand, und --upgrade hält ein Dev-Deployment mit lokalen
# Änderungen nie für aktuell.
write_build_info() {
    local commit branch changes

    commit="$(git -C "${REPO_DIR}" rev-parse HEAD)"
    branch="$(git -C "${REPO_DIR}" symbolic-ref --short -q HEAD || true)"
    changes="$(git -C "${REPO_DIR}" status --porcelain)"
    printf '%s\n' "${commit}"
    [[ -z "${branch}" ]] || printf 'branch=%s\n' "${branch}"
    [[ -z "${changes}" ]] || printf 'dirty=yes\n'
}

BUILD_INFO="$(mktemp)"
trap 'rm -f -- "${BUILD_INFO}"' EXIT
write_build_info > "${BUILD_INFO}" || {
    echo "Fehler: Commit des Checkouts nicht lesbar (git):"
    echo "  ${REPO_DIR}"
    exit 1
}


BIN_CHANGES="$(
    compare_dir \
        "${REPO_DIR}/bin" \
        "${TARGET}/bin"
)"

STATIC_CHANGES="$(
    compare_dir \
        "${REPO_DIR}/static" \
        "${TARGET}/static"
)"

# collector.yaml gehört dem Betreiber: nur anlegen, wenn sie fehlt. Eine
# Abweichung von der Vorlage wird gezeigt, aber nicht übernommen.
CONFIG_CHANGES=""
CONFIG_NOTE=""
if [[ ! -f "${TARGET}/config/collector.yaml" ]]; then
    CONFIG_CHANGES=">f+++++++++ collector.yaml"
elif ! cmp -s "${REPO_DIR}/config/collector.yaml" "${TARGET}/config/collector.yaml"; then
    CONFIG_NOTE="$(
        diff -u \
            --label "installiert: ${TARGET}/config/collector.yaml" \
            --label "Vorlage: config/collector.yaml" \
            "${TARGET}/config/collector.yaml" \
            "${REPO_DIR}/config/collector.yaml" || true
    )"
fi

REVISION_CHANGES="$(
    compare_file \
        "${BUILD_INFO}" \
        "${TARGET}/REVISION" \
        REVISION
)"

VERSION_CHANGES="$(
    compare_file \
        "${REPO_DIR}/VERSION" \
        "${TARGET}/VERSION"
)"

UNIT_CHANGES=()
for unit in "${MONITOR_UNITS[@]}"; do
    if ! cmp -s "${REPO_DIR}/systemd/${unit}" "${SERVICE_DIR}/${unit}"; then
        UNIT_CHANGES+=("${unit}")
    fi
done


if [[ -n "${CONFIG_NOTE}" ]]; then
    echo
    echo "--- config/collector.yaml (nur Hinweis, wird nicht übernommen)"
    printf '%s\n' "${CONFIG_NOTE}"
fi

if [[ -z "${BIN_CHANGES}" &&
      -z "${STATIC_CHANGES}" &&
      -z "${CONFIG_CHANGES}" &&
      -z "${VERSION_CHANGES}" &&
      -z "${REVISION_CHANGES}" &&
      ${#UNIT_CHANGES[@]} -eq 0 ]]; then

    echo "Keine deploybaren Änderungen gefunden."
    exit 0
fi

echo
echo "Änderungen für Dev-Deployment:"
echo

if [[ -n "${BIN_CHANGES}" ]]; then
    echo "--- bin/"
    printf '%s\n' "${BIN_CHANGES}"
    echo
fi

if [[ -n "${CONFIG_CHANGES}" ]]; then
    echo "--- config/collector.yaml"
    printf '%s\n' "${CONFIG_CHANGES}"
    echo
fi

if [[ -n "${VERSION_CHANGES}" ]]; then
    echo "--- VERSION"
    printf '%s\n' "${VERSION_CHANGES}"
    echo
fi

if [[ -n "${REVISION_CHANGES}" ]]; then
    echo "--- REVISION"
    sed 's/^/    /' "${BUILD_INFO}"
    echo
fi

if [[ -n "${STATIC_CHANGES}" ]]; then
    echo "--- static/"
    printf '%s\n' "${STATIC_CHANGES}"
    echo
fi

if (( ${#UNIT_CHANGES[@]} > 0 )); then
    echo "--- systemd/"
    printf '%s\n' "${UNIT_CHANGES[@]}"
    echo
fi


if (( DRY_RUN )); then
    echo "Dry-Run: Es wurden keine Dateien verändert."
    exit 0
fi


# ------------------------------------------------------------
# Deployment
# ------------------------------------------------------------

echo "Übertrage Repository-Stand nach ${TARGET} ..."

if [[ -n "${BIN_CHANGES}" ]]; then
    sudo rsync \
        -rlc \
        --delete \
        --exclude='__pycache__/' \
        --exclude='*.pyc' \
        --chown=mediamtxmon:mediamtxmon \
        "${REPO_DIR}/bin/" \
        "${TARGET}/bin/"
fi

if [[ -n "${STATIC_CHANGES}" ]]; then
    sudo rsync \
        -rlc \
        --delete \
        --chown=mediamtxmon:mediamtxmon \
        "${REPO_DIR}/static/" \
        "${TARGET}/static/"
fi

if [[ -n "${CONFIG_CHANGES}" ]]; then
    sudo install \
        -o mediamtxmon \
        -g mediamtxmon \
        -m 0644 \
        "${REPO_DIR}/config/collector.yaml" \
        "${TARGET}/config/collector.yaml"
fi

if [[ -n "${VERSION_CHANGES}" ]]; then
    sudo install \
        -o mediamtxmon \
        -g mediamtxmon \
        -m 0644 \
        "${REPO_DIR}/VERSION" \
        "${TARGET}/VERSION"
fi

if [[ -n "${REVISION_CHANGES}" ]]; then
    sudo install \
        -o mediamtxmon \
        -g mediamtxmon \
        -m 0644 \
        "${BUILD_INFO}" \
        "${TARGET}/REVISION"
fi

if (( ${#UNIT_CHANGES[@]} > 0 )); then
    for unit in "${UNIT_CHANGES[@]}"; do
        sudo install \
            -m 0644 \
            "${REPO_DIR}/systemd/${unit}" \
            "${SERVICE_DIR}/${unit}"
    done

    sudo systemctl daemon-reload
fi


# ------------------------------------------------------------
# Dienste
# ------------------------------------------------------------

if [[ -n "${BIN_CHANGES}" ||
      -n "${CONFIG_CHANGES}" ||
      ${#UNIT_CHANGES[@]} -gt 0 ]]; then
    echo
    echo "Backend, collector.yaml oder Monitor-Unit geändert."
    echo "Starte Monitoring-Dienste neu ..."

    sudo systemctl restart \
        "${SERVICE_API}" \
        "${SERVICE_COLLECTOR}" \
        "${SERVICE_SYSTEM}"

    echo
    echo "Dienststatus:"

    systemctl is-active \
        "${SERVICE_API}" \
        "${SERVICE_COLLECTOR}" \
        "${SERVICE_SYSTEM}"
else
    echo
    echo "Kein Backend, keine collector.yaml und keine Monitor-Unit geändert."
    echo "Kein Service-Neustart erforderlich."
fi

echo
echo "Dev-Deployment abgeschlossen."
echo "Browser neu laden und Änderung prüfen."

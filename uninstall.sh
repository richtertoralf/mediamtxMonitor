#!/usr/bin/env bash
# Uninstaller of MediaMTX Monitor (also: sudo mediamtx-monitor --uninstall).
#
# Deletes only what is clearly the monitor's own: the program files listed in
# the installation marker, which install.sh and the upgrade write, bytecode
# and the pip cache those programs create, the monitor units and the command.
# Without --purge, collector.yaml and the service account stay for a later
# reinstall; --purge also removes them, the JSON copies and the marker.
#
# Never touches MediaMTX or Redis, including the monitor's keys in Redis.
# Never follows symlinks. Deletes nothing if the marker is missing or damaged,
# and keeps every file the marker does not list.
set -euo pipefail

readonly DEFAULT_INSTALL_DIR="/opt/mediamtx-monitoring-backend"
readonly INSTALL_DIR="${MEDIAMTX_MONITOR_INSTALL_DIR:-$DEFAULT_INSTALL_DIR}"
readonly CLI_PATH="${MEDIAMTX_MONITOR_CLI_PATH:-/usr/local/bin/mediamtx-monitor}"
readonly SERVICE_DIR="${MEDIAMTX_MONITOR_SERVICE_DIR:-/etc/systemd/system}"
readonly SERVICE_USER="${MEDIAMTX_MONITOR_SERVICE_USER:-mediamtxmon}"
readonly MARKER_NAME=".mediamtx-monitor-install"
readonly MARKER="$INSTALL_DIR/$MARKER_NAME"
readonly MARKER_HEADER="mediamtx-monitor-install 1"
readonly CONFIG_REL="config/collector.yaml"
# Written by install.sh and the upgrade; only these appear in the marker.
readonly PROGRAM_ITEMS=(bin static venv requirements.txt VERSION REVISION uninstall.sh)
readonly SERVICES=(mediamtx-api.service mediamtx-collector.service mediamtx-system.service)
# Lines that identify the monitor's own unit files and command.
readonly UNIT_SIGNATURE="WorkingDirectory=/opt/mediamtx-monitoring-backend"
readonly CLI_SIGNATURE='readonly DEFAULT_INSTALL_DIR="/opt/mediamtx-monitoring-backend"'

FILES=()
LINKS=()
DIRS=()
ACCOUNT_RECORDED=0
OWN_UNITS=()
KEPT=()
FAILED=0
declare -A REPORTED_LINKS=()

fail() {
  printf 'Fehler: %s\n' "$*" >&2
  exit 1
}

# Unclear ownership: stop before anything is changed.
refuse() {
  printf 'Fehler: %s\nNichts wurde gelöscht.\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'USAGE'
Verwendung: sudo ./uninstall.sh [--purge] [--yes]
       sudo mediamtx-monitor --uninstall [--purge] [--yes]

  ohne Option  entfernt Programm, venv, Monitor-Units und Kommando;
               collector.yaml und Dienstkonto bleiben für eine erneute
               Installation
  --purge      entfernt zusätzlich collector.yaml, die JSON-Kopien, die
               Installationsmarke und das vom Installer angelegte Dienstkonto
  --yes        ersetzt nur die Rückfrage

MediaMTX und Redis bleiben immer erhalten, mit Konfiguration und Daten.
USAGE
}

marker_records_account() {
  local file=$1
  [ -f "$file" ] && [ ! -L "$file" ] && \
    [ "$(head -n 1 -- "$file")" = "$MARKER_HEADER" ] && \
    grep -qxF "account $SERVICE_USER" -- "$file"
}

# Called by install.sh and the upgrade right after they wrote the program
# files into DIR: lists those files as the monitor's own.
write_marker() {
  local dir=$1 account=$2 previous=$3 item tmp
  local items=()
  if [ ! -d "$dir" ] || [ -L "$dir" ]; then
    fail "Kein Verzeichnis: $dir"
  fi
  for item in "${PROGRAM_ITEMS[@]}"; do
    if [ -e "$dir/$item" ] || [ -L "$dir/$item" ]; then
      items+=("$item")
    fi
  done
  if [ -z "$account" ] && [ -n "$previous" ] && marker_records_account "$previous"; then
    account=$SERVICE_USER
  fi
  tmp=$(mktemp "$dir/$MARKER_NAME.XXXXXX")
  {
    printf '%s\n' "$MARKER_HEADER"
    [ -z "$account" ] || printf 'account %s\n' "$account"
    printf 'config %s\n' "$CONFIG_REL"
    if [ "${#items[@]}" -gt 0 ]; then
      (cd "$dir" && find "${items[@]}" \
        \( -type d -printf 'dir %p\n' \) -o \
        \( -type l -printf 'link %p\n' \) -o \
        \( -type f -printf 'file %p\n' \))
    fi
  } > "$tmp"
  chmod 0644 "$tmp"
  mv -f -- "$tmp" "$dir/$MARKER_NAME"
}

valid_relative() {
  [ -n "$1" ] || return 1
  case "/$1/" in
    *//*|*/../*|*/./*) return 1 ;;
  esac
}

in_program_items() {
  local first=${1%%/*} item
  for item in "${PROGRAM_ITEMS[@]}"; do
    [ "$first" != "$item" ] || return 0
  done
  return 1
}

load_marker() {
  local line kind path count=0
  if [ ! -d "$INSTALL_DIR" ] || [ -L "$INSTALL_DIR" ]; then
    refuse "Keine Monitor-Installation unter $INSTALL_DIR (fehlt, kein Verzeichnis oder Symlink)."
  fi
  if [ ! -f "$MARKER" ] || [ -L "$MARKER" ]; then
    refuse "Installationsmarke $MARKER fehlt; welche Dateien zum Monitor gehören, ist unklar." \
      "Bestehende Installationen erhalten sie mit: sudo mediamtx-monitor --upgrade"
  fi
  while IFS= read -r line || [ -n "$line" ]; do
    count=$((count + 1))
    if [ "$count" -eq 1 ]; then
      [ "$line" = "$MARKER_HEADER" ] || refuse "Unbekanntes Format der Installationsmarke $MARKER."
      continue
    fi
    kind=${line%% *}
    path=${line#* }
    [ "$kind" != "$line" ] || refuse "Beschädigte Zeile $count in $MARKER."
    case "$kind" in
      account)
        [ "$path" = "$SERVICE_USER" ] || refuse "Fremdes Konto in $MARKER: $path"
        ACCOUNT_RECORDED=1
        continue
        ;;
      state)
        [ "$path" = uninstalled ] || refuse "Beschädigte Zeile $count in $MARKER."
        continue
        ;;
      config)
        [ "$path" = "$CONFIG_REL" ] || refuse "Unerwartete Konfiguration in $MARKER: $path"
        continue
        ;;
    esac
    if ! valid_relative "$path" || ! in_program_items "$path"; then
      refuse "Ungültiger Pfad in $MARKER: $path"
    fi
    case "$kind" in
      file) FILES+=("$path") ;;
      link) LINKS+=("$path") ;;
      dir) DIRS+=("$path") ;;
      *) refuse "Beschädigte Zeile $count in $MARKER." ;;
    esac
  done < "$MARKER"
  [ "$count" -ge 1 ] || refuse "Leere Installationsmarke $MARKER."
}

# Prints the first parent of REL below INSTALL_DIR that is a symlink.
linked_parent() {
  local rest=$1 prefix=""
  while [[ "$rest" == */* ]]; do
    prefix+=${rest%%/*}
    rest=${rest#*/}
    if [ -L "$INSTALL_DIR/$prefix" ]; then
      printf '%s\n' "$prefix"
      return 0
    fi
    prefix+=/
  done
  return 1
}

keep() {
  KEPT+=("$1")
}

skip_linked_parent() {
  local parent
  parent=$(linked_parent "$1") || return 1
  if [ -z "${REPORTED_LINKS[$parent]:-}" ]; then
    REPORTED_LINKS[$parent]=1
    keep "$INSTALL_DIR/$parent (Symlink; nichts darunter gelöscht)"
  fi
  return 0
}

own_unit() {
  local file="$SERVICE_DIR/$1"
  [ -f "$file" ] && [ ! -L "$file" ] && grep -qxF "$UNIT_SIGNATURE" -- "$file"
}

own_cli() {
  [ -f "$CLI_PATH" ] && [ ! -L "$CLI_PATH" ] && grep -qxF "$CLI_SIGNATURE" -- "$CLI_PATH"
}

owned_by_service_user() {
  [ "$(stat -c %U -- "$1" 2>/dev/null)" = "$SERVICE_USER" ]
}

# JSON copies of the snapshots at the paths set in collector.yaml (the
# template sets both). Only regular files of the service account count as the
# monitor's data.
json_copies() {
  local config="$INSTALL_DIR/$CONFIG_REL" path
  if [ ! -f "$config" ] || [ -L "$config" ] || linked_parent "$CONFIG_REL" >/dev/null; then
    return 0
  fi
  sed -nE 's/^[[:space:]]+output_json_path:[[:space:]]*["'\'']?([^"'\''#[:space:]]+)["'\'']?[[:space:]]*(#.*)?$/\1/p' \
    -- "$config" | sort -u | while IFS= read -r path; do
    case "$path" in
      /*.json) ;;
      *) continue ;;
    esac
    if [ -f "$path" ] && [ ! -L "$path" ] && owned_by_service_user "$path"; then
      printf '%s\n' "$path"
    fi
  done
}

pip_cache_is_own() {
  local cache="$INSTALL_DIR/.cache"
  [ -d "$cache/pip" ] && [ ! -L "$cache" ] && [ ! -L "$cache/pip" ] && \
    [ -z "$(find "$cache/pip" ! -user "$SERVICE_USER" -print -quit)" ]
}

show_plan() {
  local purge=$1 unit path
  local remove=() stays=()

  for unit in "${SERVICES[@]}"; do
    if own_unit "$unit"; then
      OWN_UNITS+=("$unit")
      remove+=("$SERVICE_DIR/$unit (Dienst wird gestoppt und deaktiviert)")
    elif [ -e "$SERVICE_DIR/$unit" ] || [ -L "$SERVICE_DIR/$unit" ]; then
      stays+=("$SERVICE_DIR/$unit (nicht als Monitor-Unit erkennbar)")
    fi
    if [ -e "$SERVICE_DIR/$unit.d" ]; then
      stays+=("$SERVICE_DIR/$unit.d (Drop-in, nicht vom Monitor angelegt)")
    fi
  done
  if own_cli; then
    remove+=("$CLI_PATH")
  elif [ -e "$CLI_PATH" ] || [ -L "$CLI_PATH" ]; then
    stays+=("$CLI_PATH (nicht als Monitor-Kommando erkennbar)")
  fi
  if [ $((${#FILES[@]} + ${#LINKS[@]})) -gt 0 ]; then
    remove+=("Programm in $INSTALL_DIR: $((${#FILES[@]} + ${#LINKS[@]})) Dateien laut Installationsmarke, dazu Bytecode")
  fi
  if pip_cache_is_own; then
    remove+=("$INSTALL_DIR/.cache/pip (pip-Cache von Installation und Upgrade)")
  fi

  if [ "$purge" -eq 1 ]; then
    [ ! -e "$INSTALL_DIR/$CONFIG_REL" ] || remove+=("$INSTALL_DIR/$CONFIG_REL")
    while IFS= read -r path; do
      remove+=("$path (JSON-Kopie)")
    done < <(json_copies)
    remove+=("$MARKER (Installationsmarke)")
    if [ "$ACCOUNT_RECORDED" -eq 1 ]; then
      remove+=("Dienstkonto und Gruppe $SERVICE_USER (vom Installer angelegt)")
    else
      stays+=("Dienstkonto $SERVICE_USER (nicht als vom Installer angelegt belegt)")
    fi
  else
    [ ! -e "$INSTALL_DIR/$CONFIG_REL" ] || stays+=("$INSTALL_DIR/$CONFIG_REL (entfernen mit --purge)")
    if [ "$ACCOUNT_RECORDED" -eq 1 ]; then
      stays+=("Dienstkonto $SERVICE_USER (entfernen mit --purge)")
    else
      stays+=("Dienstkonto $SERVICE_USER (nicht als vom Installer angelegt belegt; bleibt auch mit --purge)")
    fi
  fi
  stays+=("Dateien in $INSTALL_DIR, die nicht in der Installationsmarke stehen")
  stays+=("MediaMTX (Binary, Unit, mediamtx.yml) und Redis mit allen Daten, auch den Schlüsseln des Monitors")

  if [ "$purge" -eq 1 ]; then
    printf 'MediaMTX Monitor deinstallieren, einschließlich eigener Konfiguration und Daten (--purge).\n\n'
  else
    printf 'MediaMTX Monitor deinstallieren (Programm).\n\n'
  fi
  if [ "${#remove[@]}" -eq 0 ]; then
    return 1
  fi
  printf 'Wird entfernt:\n'
  printf '  %s\n' "${remove[@]}"
  printf '\nBleibt erhalten:\n'
  printf '  %s\n' "${stays[@]}"
  printf '\n'
}

confirm() {
  local answer=""
  printf 'Fortfahren? [j/N] '
  read -r answer || true
  case "${answer,,}" in
    j|ja|y|yes) return 0 ;;
  esac
  printf '\nAbgebrochen. Nichts wurde gelöscht.\n'
  exit 1
}

remove_units_and_cli() {
  local unit
  if [ "${#OWN_UNITS[@]}" -gt 0 ]; then
    printf 'Stoppe und deaktiviere: %s\n' "${OWN_UNITS[*]}"
    systemctl disable --now "${OWN_UNITS[@]}" || {
      printf 'Warnung: Nicht alle Dienste ließen sich stoppen oder deaktivieren.\n' >&2
      FAILED=1
    }
    for unit in "${OWN_UNITS[@]}"; do
      rm -f -- "$SERVICE_DIR/$unit"
    done
    systemctl daemon-reload || FAILED=1
    systemctl reset-failed "${OWN_UNITS[@]}" >/dev/null 2>&1 || true
  fi
  if own_cli; then
    rm -f -- "$CLI_PATH"
  fi
}

# Bytecode the services wrote at runtime beside listed program files.
remove_bytecode() {
  local dir=$1
  if [ -d "$dir" ] && [ ! -L "$dir" ]; then
    find "$dir" -maxdepth 1 -type f -name '*.pyc' -delete
    rmdir -- "$dir" 2>/dev/null || true
  fi
}

remove_program() {
  local rel path
  for rel in "${FILES[@]}"; do
    skip_linked_parent "$rel" && continue
    path="$INSTALL_DIR/$rel"
    if [ -L "$path" ]; then
      keep "$path (Symlink statt Datei)"
    elif [ -f "$path" ]; then
      rm -f -- "$path"
    fi
  done
  for rel in "${LINKS[@]}"; do
    skip_linked_parent "$rel" && continue
    path="$INSTALL_DIR/$rel"
    if [ -L "$path" ]; then
      rm -f -- "$path"
    fi
  done
  # Children before parents; a directory with foreign content stays.
  while IFS= read -r rel; do
    [ -n "$rel" ] || continue
    skip_linked_parent "$rel" && continue
    path="$INSTALL_DIR/$rel"
    if [ -L "$path" ]; then
      keep "$path (Symlink statt Verzeichnis)"
      continue
    fi
    [ -d "$path" ] || continue
    remove_bytecode "$path/__pycache__"
    [ "${rel##*/}" != __pycache__ ] || remove_bytecode "$path"
    rmdir -- "$path" 2>/dev/null || true
  done < <(printf '%s\n' "${DIRS[@]}" | LC_ALL=C sort -r)
  if pip_cache_is_own; then
    rm -rf -- "$INSTALL_DIR/.cache/pip"
    rmdir -- "$INSTALL_DIR/.cache" 2>/dev/null || true
  fi
}

# What a reinstall needs: the account record and the kept configuration.
write_remnant_marker() {
  local tmp
  tmp=$(mktemp "$INSTALL_DIR/$MARKER_NAME.XXXXXX")
  {
    printf '%s\n' "$MARKER_HEADER"
    [ "$ACCOUNT_RECORDED" -eq 0 ] || printf 'account %s\n' "$SERVICE_USER"
    printf 'state uninstalled\n'
    printf 'config %s\n' "$CONFIG_REL"
  } > "$tmp"
  chmod 0644 "$tmp"
  mv -f -- "$tmp" "$MARKER"
}

purge_own_data() {
  local config="$INSTALL_DIR/$CONFIG_REL" path members
  local copies=()
  mapfile -t copies < <(json_copies)
  if skip_linked_parent "$CONFIG_REL"; then
    :
  elif [ -L "$config" ]; then
    keep "$config (Symlink)"
  elif [ -f "$config" ]; then
    rm -f -- "$config"
  fi
  if [ -d "$INSTALL_DIR/config" ] && [ ! -L "$INSTALL_DIR/config" ]; then
    rmdir -- "$INSTALL_DIR/config" 2>/dev/null || true
  fi
  for path in "${copies[@]}"; do
    rm -f -- "$path"
  done
  rm -f -- "$MARKER"
  rmdir -- "$INSTALL_DIR" 2>/dev/null || true

  [ "$ACCOUNT_RECORDED" -eq 1 ] || return 0
  if getent passwd "$SERVICE_USER" >/dev/null 2>&1; then
    printf 'Entferne Dienstkonto: %s\n' "$SERVICE_USER"
    userdel "$SERVICE_USER" || {
      printf 'Warnung: Dienstkonto %s ließ sich nicht entfernen.\n' "$SERVICE_USER" >&2
      FAILED=1
    }
  fi
  if getent group "$SERVICE_USER" >/dev/null 2>&1; then
    members=$(getent group "$SERVICE_USER" | cut -d: -f4)
    if [ -n "$members" ]; then
      keep "Gruppe $SERVICE_USER (hat weitere Mitglieder: $members)"
    else
      groupdel "$SERVICE_USER" || FAILED=1
    fi
  fi
}

report_remaining() {
  local purge=$1 entry count=0
  local remaining=()
  if [ -d "$INSTALL_DIR" ] && [ ! -L "$INSTALL_DIR" ]; then
    while IFS= read -r entry; do
      if [ "$purge" -eq 0 ] && { [ "$entry" = "$MARKER_NAME" ] || [ "$entry" = "$CONFIG_REL" ]; }; then
        continue
      fi
      remaining+=("$entry")
    done < <(find "$INSTALL_DIR" -mindepth 1 \( -type d -empty -o ! -type d \) -printf '%P\n' | LC_ALL=C sort)
  fi
  if [ "${#KEPT[@]}" -eq 0 ] && [ "${#remaining[@]}" -eq 0 ]; then
    return 0
  fi
  printf '\nNicht gelöscht (nicht eindeutig vom Monitor, bitte selbst prüfen):\n'
  [ "${#KEPT[@]}" -eq 0 ] || printf '  %s\n' "${KEPT[@]}"
  for entry in "${remaining[@]}"; do
    count=$((count + 1))
    if [ "$count" -le 20 ]; then
      printf '  %s/%s\n' "$INSTALL_DIR" "$entry"
    fi
  done
  if [ "$count" -gt 20 ]; then
    printf '  … und %s weitere in %s\n' "$((count - 20))" "$INSTALL_DIR"
  fi
}

main() {
  local purge=0 assume_yes=0 account="" previous=""

  if [ "${1:-}" = --write-marker ]; then
    [ "$#" -ge 2 ] || { usage >&2; exit 2; }
    local dir=$2
    shift 2
    while [ "$#" -gt 0 ]; do
      case "$1" in
        --account-created) account=$SERVICE_USER; shift ;;
        --previous) [ "$#" -ge 2 ] || { usage >&2; exit 2; }; previous=$2; shift 2 ;;
        *) usage >&2; exit 2 ;;
      esac
    done
    write_marker "$dir" "$account" "$previous"
    return 0
  fi

  while [ "$#" -gt 0 ]; do
    case "$1" in
      --purge) purge=1 ;;
      --yes) assume_yes=1 ;;
      -h|--help) usage; return 0 ;;
      *) usage >&2; exit 2 ;;
    esac
    shift
  done

  if [ "$INSTALL_DIR" = "$DEFAULT_INSTALL_DIR" ] && [ "${EUID:-$(id -u)}" -ne 0 ]; then
    fail "Root-Rechte sind erforderlich. Aufruf: sudo mediamtx-monitor --uninstall"
  fi

  load_marker
  if ! show_plan "$purge"; then
    printf 'Das Programm ist bereits entfernt; es bleiben %s und das Dienstkonto.\n' "$INSTALL_DIR/$CONFIG_REL"
    printf 'Vollständig entfernen: sudo ./uninstall.sh --purge\n'
    return 0
  fi
  [ "$assume_yes" -eq 1 ] || confirm

  remove_units_and_cli
  remove_program
  if [ "$purge" -eq 1 ]; then
    purge_own_data
  else
    write_remnant_marker
  fi
  report_remaining "$purge"

  printf '\n'
  if [ "$purge" -eq 0 ] && [ -f "$INSTALL_DIR/$CONFIG_REL" ]; then
    printf 'Konfiguration erhalten: %s\n' "$INSTALL_DIR/$CONFIG_REL"
    printf 'Eine erneute Installation mit install.sh übernimmt sie.\n'
  fi
  printf 'MediaMTX und Redis blieben unverändert, mit Konfiguration und Daten.\n'
  if [ "$FAILED" -ne 0 ]; then
    printf 'Deinstallation unvollständig; Meldungen oben beachten.\n' >&2
    exit 1
  fi
  printf 'Deinstallation abgeschlossen.\n'
}

main "$@"

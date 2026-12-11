#!/bin/bash
set -Eeuo pipefail

readonly INSTALL_DIR="/opt/mediamtx-monitoring-backend"
readonly MEDIAMTX_BIN="/usr/local/bin/mediamtx"
readonly MONITOR_CLI="/usr/local/bin/mediamtx-monitor"
MEDIAMTX_CONFIG="/usr/local/etc/mediamtx.yml"
readonly SERVICE_DIR="/etc/systemd/system"
readonly SERVICE_USER="mediamtxmon"
readonly SERVICE_GROUP="mediamtxmon"
# Installation marker of uninstall.sh; "state uninstalled" marks what an
# uninstall without --purge left for a reinstall.
readonly MARKER="$INSTALL_DIR/.mediamtx-monitor-install"
readonly PROGRAM_ITEMS=(bin static venv requirements.txt VERSION REVISION uninstall.sh)
readonly MINIMUM_MEDIAMTX_VERSION="1.21.0"
readonly DEFAULT_MEDIAMTX_VERSION="1.22.1"
# Wartezeit, solange ein anderer Paketmanager (etwa unattended-upgrades kurz
# nach dem Start) die apt-Sperren hält.
readonly APT_LOCK_TIMEOUT=600
readonly APT_LOCK_INTERVAL=10
INSTALL_MODE=""

fail() {
  printf 'Fehler: %s\n' "$*" >&2
  exit 1
}

warn() {
  printf 'WARNUNG: %s\n' "$*" >&2
}

# apt-get update kann nicht auf seine Listen-Sperre warten (DPkg::Lock::Timeout
# gilt nur für die dpkg-Sperre beim Installieren); es wird deshalb wiederholt,
# solange ein anderer Paketmanager die Sperre hält. Andere Fehler brechen ab.
apt_update() {
  local output status deadline=$((SECONDS + APT_LOCK_TIMEOUT))
  while :; do
    status=0
    output=$(LC_ALL=C apt-get update 2>&1) || status=$?
    printf '%s\n' "$output"
    [ "$status" -ne 0 ] || return 0
    if [[ "$output" != *"Could not get lock"* ]] || [ "$SECONDS" -ge "$deadline" ]; then
      return "$status"
    fi
    printf 'apt wird von einem anderen Paketmanager benutzt; neuer Versuch in %s s (höchstens %s s).\n' \
      "$APT_LOCK_INTERVAL" "$APT_LOCK_TIMEOUT"
    sleep "$APT_LOCK_INTERVAL"
  done
}

# Git im Checkout als dessen Eigentümer: Als root lehnt git ein fremdes
# Repository ab (safe.directory).
git_in_checkout() {
  local owner
  owner=$(stat -c %U "$SCRIPT_DIR") || return 1
  if [ "$owner" = root ]; then
    git -C "$SCRIPT_DIR" "$@"
  else
    runuser -u "$owner" -- git -C "$SCRIPT_DIR" "$@"
  fi
}

# REVISION für --version und --upgrade: Commit, Branch und lokale Änderungen
# des Checkouts (Format: mediamtx-monitor). Ohne git oder Checkout bleibt der
# Commit unbekannt; das nächste Upgrade aktualisiert dann einmal.
write_build_info() {
  local target=$1 commit branch changes
  command -v git >/dev/null 2>&1 || return 0
  commit=$(git_in_checkout rev-parse HEAD 2>/dev/null) || return 0
  [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || return 0
  branch=$(git_in_checkout symbolic-ref --short -q HEAD 2>/dev/null) || branch=""
  changes=$(git_in_checkout status --porcelain 2>/dev/null) || changes="unknown"
  {
    printf '%s\n' "$commit"
    [ -z "$branch" ] || printf 'branch=%s\n' "$branch"
    [ -z "$changes" ] || printf 'dirty=yes\n'
  } > "$target"
}

usage() {
  printf 'Verwendung: sudo ./install.sh [--mediamtx-version VERSION] [--mediamtx-api-url URL --mediamtx-webrtc-url URL] [--mediamtx-config DATEI] [--mediamtx-api-port PORT] [--mediamtx-webrtc-port PORT]\n' >&2
}

MEDIAMTX_VERSION="$DEFAULT_MEDIAMTX_VERSION"
MEDIAMTX_API_URL=""
MEDIAMTX_WEBRTC_URL=""
MEDIAMTX_API_PORT=9997
MEDIAMTX_WEBRTC_PORT=8889
PORTS_EXPLICIT=false
while [ "$#" -gt 0 ]; do
  [ "$#" -ge 2 ] || { usage; exit 2; }
  case "$1" in
    --mediamtx-version) MEDIAMTX_VERSION="${2#v}" ;;
    --mediamtx-api-url) MEDIAMTX_API_URL="$2" ;;
    --mediamtx-webrtc-url) MEDIAMTX_WEBRTC_URL="$2" ;;
    --mediamtx-config) MEDIAMTX_CONFIG="$2" ;;
    --mediamtx-api-port) MEDIAMTX_API_PORT="$2"; PORTS_EXPLICIT=true ;;
    --mediamtx-webrtc-port) MEDIAMTX_WEBRTC_PORT="$2"; PORTS_EXPLICIT=true ;;
    *) usage; exit 2 ;;
  esac
  shift 2
done
for port in "$MEDIAMTX_API_PORT" "$MEDIAMTX_WEBRTC_PORT"; do
  if [[ ! "$port" =~ ^[1-9][0-9]{0,4}$ ]] || (( port > 65535 )); then
    fail "Ungültiger Port."
  fi
done

if [[ ! "$MEDIAMTX_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  printf 'Fehler: Ungültige MediaMTX-Version: %s\n' "$MEDIAMTX_VERSION" >&2
  usage
  exit 2
fi
readonly MEDIAMTX_VERSION
version_is_at_least() {
  local current_major current_minor current_patch minimum_major minimum_minor minimum_patch
  IFS=. read -r current_major current_minor current_patch <<< "$1"
  IFS=. read -r minimum_major minimum_minor minimum_patch <<< "$2"
  (( current_major > minimum_major )) ||
    (( current_major == minimum_major && current_minor > minimum_minor )) ||
    (( current_major == minimum_major && current_minor == minimum_minor && current_patch >= minimum_patch ))
}
version_is_at_least "$MEDIAMTX_VERSION" "$MINIMUM_MEDIAMTX_VERSION" || \
  fail "MediaMTX v$MEDIAMTX_VERSION wird nicht unterstützt; erforderlich ist v$MINIMUM_MEDIAMTX_VERSION oder neuer."

read_runtime_version() {
  local info_json="$1"
  printf '%s' "$info_json" | python3 -c '
import json
import re
import sys
from datetime import datetime
try:
    info = json.load(sys.stdin)
    datetime.fromisoformat(info["started"].replace("Z", "+00:00"))
    value = info.get("version")
except (ValueError, AttributeError, KeyError, TypeError):
    value = None
if isinstance(value, str) and re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", value):
    print(value.removeprefix("v"))
'
}

if [ "${EUID:-$(id -u)}" -ne 0 ]; then
  fail "Root-Rechte sind erforderlich. Aufruf: sudo ./install.sh"
fi

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)

# Betriebssysteminformationen einlesen.
# /etc/os-release ist üblicherweise ein Link auf /usr/lib/os-release.
if [ -r /etc/os-release ]; then
  OS_RELEASE_FILE="/etc/os-release"
elif [ -r /usr/lib/os-release ]; then
  OS_RELEASE_FILE="/usr/lib/os-release"
else
  fail "Keine lesbare os-release-Datei gefunden."
fi

# shellcheck disable=SC1090
source "$OS_RELEASE_FILE"

readonly OS_ID="${ID:-unknown}"
readonly OS_ID_LIKE="${ID_LIKE:-}"
readonly OS_NAME="${PRETTY_NAME:-unbekannt}"

[ "$(uname -s)" = "Linux" ] || \
  fail "Nicht unterstütztes Betriebssystem: $(uname -s). Unterstützt wird nur Linux."

# Debian meldet ID=debian.
# Ubuntu und andere Debian-Abkömmlinge melden normalerweise ID_LIKE=debian.
case " $OS_ID $OS_ID_LIKE " in
  *" debian "*)
    ;;
  *)
    fail "Nicht unterstütztes Betriebssystem: $OS_NAME. Erforderlich ist ein Debian-basiertes Linux."
    ;;
esac

# Der Installer benötigt apt, dpkg und systemd.
for required_command in apt-get dpkg systemctl; do
  command -v "$required_command" >/dev/null 2>&1 || \
    fail "Erforderliches Programm fehlt: $required_command"
done

# dpkg bestimmt die Architektur des installierten Userspace.
DEB_ARCH="$(dpkg --print-architecture 2>/dev/null)" || \
  fail "Die Debian-Architektur konnte nicht ermittelt werden."

# uname unterscheidet bei 32-Bit-ARM zwischen ARMv6 und ARMv7.
MACHINE_ARCH="$(uname -m)"

case "${DEB_ARCH}:${MACHINE_ARCH}" in
  amd64:x86_64|amd64:amd64)
    MEDIAMTX_ARCH="amd64"
    ;;

  arm64:aarch64|arm64:arm64)
    MEDIAMTX_ARCH="arm64"
    ;;

  # 32-Bit-ARMv6, beispielsweise ältere Raspberry-Pi-Systeme.
  armhf:armv6l|armhf:armv6)
    MEDIAMTX_ARCH="armv6"
    warn "Ein 32-Bit-ARMv6-System wurde erkannt."
    warn "Dieses System wurde nicht getestet. Die Installation wird nicht empfohlen, aber trotzdem fortgesetzt."
    ;;

  # 32-Bit-ARMv7-Userspace.
  armhf:armv7l|armhf:armv7|armhf:armv8l)
    MEDIAMTX_ARCH="armv7"
    warn "Ein 32-Bit-ARMv7-System wurde erkannt."
    warn "Dieses System wurde nicht getestet. Die Installation wird nicht empfohlen, aber trotzdem fortgesetzt."
    ;;

  # 32-Bit-Userspace auf einem 64-Bit-ARM-Kernel.
  armhf:aarch64|armhf:arm64)
    MEDIAMTX_ARCH="armv7"
    warn "Ein 32-Bit-ARM-Userspace auf einem 64-Bit-ARM-Kernel wurde erkannt."
    warn "Dieses System wurde nicht getestet. Die Installation wird nicht empfohlen, aber trotzdem fortgesetzt."
    ;;

  i386:*|i686:*)
    fail "Ein 32-Bit-x86-System wurde erkannt. Für diese Architektur steht kein vorgesehenes MediaMTX-Archiv zur Verfügung."
    ;;

  *)
    fail "Nicht unterstützte Architektur: dpkg=$DEB_ARCH, uname=$MACHINE_ARCH."
    ;;
esac

readonly DEB_ARCH
readonly MACHINE_ARCH
readonly MEDIAMTX_ARCH

printf 'Betriebssystem: %s\n' "$OS_NAME"
printf 'Architektur: dpkg=%s, uname=%s -> MediaMTX linux_%s\n' \
  "$DEB_ARCH" "$MACHINE_ARCH" "$MEDIAMTX_ARCH"

required_sources=(
  "$SCRIPT_DIR/requirements.txt"
  "$SCRIPT_DIR/bin/check_reuse_config.py"
  "$SCRIPT_DIR/VERSION"
  "$SCRIPT_DIR/mediamtx-monitor"
  "$SCRIPT_DIR/uninstall.sh"
  "$SCRIPT_DIR/config/collector.yaml"
  "$SCRIPT_DIR/config/monitor-preview-path.yml"
  "$SCRIPT_DIR/systemd/mediamtx.service"
  "$SCRIPT_DIR/systemd/mediamtx-api.service"
  "$SCRIPT_DIR/systemd/mediamtx-collector.service"
  "$SCRIPT_DIR/systemd/mediamtx-system.service"
  "$SCRIPT_DIR/static/index.html"
)
for source_file in "${required_sources[@]}"; do
  # shellcheck disable=SC2015 # fail soll bei jeder fehlgeschlagenen Prüfung greifen.
  [ -f "$source_file" ] && [ -r "$source_file" ] || fail "Erforderliche Repository-Datei fehlt: $source_file"
done

for source_glob in "$SCRIPT_DIR"/bin/*.py "$SCRIPT_DIR"/static/css/*.css "$SCRIPT_DIR"/static/js/*.js; do
  [ -f "$source_glob" ] || fail "Erforderliche Repository-Datei fehlt: $source_glob"
done

binary_present=false
config_present=false
unit_present=false
path_mediamtx="$(command -v mediamtx 2>/dev/null || true)"
foreign_path=false
if [ -n "$path_mediamtx" ] && [ "$path_mediamtx" != "$MEDIAMTX_BIN" ]; then
  foreign_path=true
fi
[ -e "$MEDIAMTX_BIN" ] || [ -L "$MEDIAMTX_BIN" ] && binary_present=true
[ -e "$MEDIAMTX_CONFIG" ] || [ -L "$MEDIAMTX_CONFIG" ] && config_present=true
unit_load_state="$(systemctl show mediamtx.service --property=LoadState --value 2>/dev/null || true)"
case "$unit_load_state" in
  loaded|masked)
    unit_present=true
    ;;
esac

if [ "$foreign_path" = true ]; then
  printf 'Konflikt: Eine andere MediaMTX-Binary ist im PATH sichtbar: %s\n' "$path_mediamtx" >&2
  printf 'Die Installation wurde nicht verändert.\n' >&2
  exit 1
elif [ "$binary_present" = false ] && [ "$config_present" = false ] && [ "$unit_present" = false ] && [ -z "$path_mediamtx" ]; then
  INSTALL_MODE=fresh
  printf 'Keine vorhandene MediaMTX-Installation erkannt.\n'
  printf 'MediaMTX v%s wird installiert.\n' "$MEDIAMTX_VERSION"
  printf 'Die MediaMTX-Konfiguration wird aus der mediamtx.yml von Release v%s erzeugt\n' "$MEDIAMTX_VERSION"
  printf 'und um API, RTSP, WebRTC und die Vorschauregel ergänzt.\n\n'
elif [ "$binary_present" = true ] && [ "$config_present" = true ] && [ "$unit_present" = true ]; then
  if [ ! -x "$MEDIAMTX_BIN" ] || [ ! -r "$MEDIAMTX_CONFIG" ] || ! systemctl is-active --quiet mediamtx.service; then
    printf 'Unvollständige MediaMTX-Installation erkannt.\n\n' >&2
    printf 'Binary:        %s\n' "$([ -x "$MEDIAMTX_BIN" ] && printf vorhanden || printf fehlt)" >&2
    printf 'Konfiguration: %s\n' "$([ -r "$MEDIAMTX_CONFIG" ] && printf vorhanden || printf fehlt)" >&2
    printf 'systemd Unit:  bekannt, Dienst nicht verwendbar\n' >&2
    printf '\nDie Installation wurde nicht verändert.\nBitte bestehende MediaMTX-Installation prüfen.\n' >&2
    exit 1
  fi
  INSTALL_MODE=reuse
  printf 'Vorhandene MediaMTX-Installation erkannt.\n'
  printf 'MediaMTX wird unverändert weiterverwendet.\n\n'
else
  printf 'Unvollständige MediaMTX-Installation erkannt.\n\n' >&2
  printf 'Binary:        %s\n' "$([ "$binary_present" = true ] && printf vorhanden || printf fehlt)" >&2
  printf 'Konfiguration: %s\n' "$([ "$config_present" = true ] && printf vorhanden || printf fehlt)" >&2
  printf 'systemd Unit:  %s\n' "$([ "$unit_present" = true ] && printf bekannt || printf fehlt)" >&2
  printf '\nDie Installation wurde nicht verändert.\nBitte bestehende MediaMTX-Installation prüfen.\n' >&2
  exit 1
fi

if [ "$INSTALL_MODE" = reuse ]; then
  [ "$PORTS_EXPLICIT" = false ] || fail "Port-Optionen gelten nur für Fresh Install; Reuse benötigt vollständige URLs."
  if [ -z "$MEDIAMTX_WEBRTC_URL" ]; then
    fail "Reuse benötigt --mediamtx-webrtc-url als vom Browser erreichbare Adresse."
  fi
  existing_version_output=$("$MEDIAMTX_BIN" --version 2>/dev/null || true)
  existing_version=$(printf '%s\n' "$existing_version_output" | grep -Eo 'v?[0-9]+\.[0-9]+\.[0-9]+' | head -n 1 | sed 's/^v//')
  if [ -z "$existing_version" ]; then
    fail "Die installierte MediaMTX-Version konnte nicht bestimmt werden; erforderlich ist v$MINIMUM_MEDIAMTX_VERSION oder neuer."
  fi
  version_is_at_least "$existing_version" "$MINIMUM_MEDIAMTX_VERSION" || \
    fail "MediaMTX v$existing_version wird nicht unterstützt; erforderlich ist v$MINIMUM_MEDIAMTX_VERSION oder neuer."
  printf 'Installierte MediaMTX-Binary v%s erfüllt die Mindestanforderung.\n' "$existing_version"
  command -v curl >/dev/null 2>&1 || \
    fail "Die erforderliche Control API-Prüfung ist nicht möglich: curl fehlt. Die Installation wurde nicht verändert."
  command -v python3 >/dev/null 2>&1 || \
    fail "Die erforderliche Control API-Prüfung ist nicht möglich: python3 fehlt. Die Installation wurde nicht verändert."
  if [ -z "$MEDIAMTX_API_URL" ]; then
    MEDIAMTX_API_URL=$(python3 "$SCRIPT_DIR/bin/check_reuse_config.py" --discover-api "$MEDIAMTX_CONFIG" "$MEDIAMTX_BIN") || \
      fail "API-Bootstrap abgebrochen. Die Installation wurde nicht verändert."
  fi
  python3 "$SCRIPT_DIR/bin/check_reuse_config.py" --validate-urls "$MEDIAMTX_API_URL" "$MEDIAMTX_WEBRTC_URL" || fail "Ungültige Endpoint-Konfiguration."
  runtime_info=$(curl --fail --silent --show-error --max-time 3 \
    "${MEDIAMTX_API_URL%/}/v3/info" 2>/dev/null) || \
    fail "Der konfigurierte MediaMTX-Control-API-Endpunkt konnte nicht erreicht werden. Adresse, TLS, Zugriff und Dienstzustand prüfen. Die Installation wurde nicht verändert."
  runtime_version=$(read_runtime_version "$runtime_info")
  if [ -z "$runtime_version" ]; then
    fail "Die erforderliche Monitor-Integration ist nicht verwendbar: /v3/info enthält keine gültige Runtime-Version oder Startzeit. Die Installation wurde nicht verändert."
  fi
  if ! version_is_at_least "$runtime_version" "$MINIMUM_MEDIAMTX_VERSION"; then
    fail "Installierte MediaMTX-Binary v$existing_version erfüllt die Mindestversion, aber der laufende Prozess verwendet noch v$runtime_version. MediaMTX muss kontrolliert neu gestartet werden. Die Installation wurde nicht verändert."
  fi
  printf 'Laufende MediaMTX-Runtime v%s erfüllt die Mindestanforderung.\n' "$runtime_version"
  python3 "$SCRIPT_DIR/bin/check_reuse_config.py" "$MEDIAMTX_API_URL" || \
    fail "Die laufende MediaMTX-Konfiguration erfüllt die Monitor-Voraussetzungen nicht. Die Installation wurde nicht verändert."
  "$MEDIAMTX_BIN" "--validate-conf=$MEDIAMTX_CONFIG" >/dev/null || \
    fail "Die vorhandene MediaMTX-Konfiguration wurde von MediaMTX abgelehnt. Die Installation wurde nicht verändert."
  existing_targets=(
    "$MONITOR_CLI"
    "$SERVICE_DIR/mediamtx-api.service"
    "$SERVICE_DIR/mediamtx-collector.service"
    "$SERVICE_DIR/mediamtx-system.service"
  )
else
  [ "$MEDIAMTX_CONFIG" = /usr/local/etc/mediamtx.yml ] || fail "--mediamtx-config gilt nur für Reuse; Fresh verwendet die mitgelieferte Unit. "
  expected_api_url="http://127.0.0.1:$MEDIAMTX_API_PORT"
  [ -z "$MEDIAMTX_API_URL" ] || [ "${MEDIAMTX_API_URL%/}" = "$expected_api_url" ] || \
    fail "Fresh Install erzeugt HTTP auf Loopback; API-Port mit --mediamtx-api-port wählen."
  MEDIAMTX_API_URL="$expected_api_url"
  if [ -z "$MEDIAMTX_WEBRTC_URL" ]; then
    preview_host=$(hostname -I | awk '{print $1}')
    [ -n "$preview_host" ] || fail "Browser-Adresse fehlt; --mediamtx-webrtc-url angeben."
    [[ "$preview_host" != *:* ]] || preview_host="[$preview_host]"
    MEDIAMTX_WEBRTC_URL="http://$preview_host:$MEDIAMTX_WEBRTC_PORT"
  fi
  existing_targets=(
    "$MEDIAMTX_BIN"
    "$MONITOR_CLI"
    "$MEDIAMTX_CONFIG"
    "$SERVICE_DIR/mediamtx.service"
    "$SERVICE_DIR/mediamtx-api.service"
    "$SERVICE_DIR/mediamtx-collector.service"
    "$SERVICE_DIR/mediamtx-system.service"
  )
fi
# Nach "mediamtx-monitor --uninstall" ohne --purge bleiben collector.yaml,
# Installationsmarke und Dienstkonto; sie werden übernommen. Programmdateien
# dürfen dann nicht mehr vorhanden sein.
REINSTALL=false
if [ ! -L "$INSTALL_DIR" ] && [ -f "$MARKER" ] && [ ! -L "$MARKER" ] && \
   grep -qx 'state uninstalled' "$MARKER"; then
  REINSTALL=true
  for item in "${PROGRAM_ITEMS[@]}"; do
    existing_targets+=("$INSTALL_DIR/$item")
  done
  if [ -L "$INSTALL_DIR/config" ] || [ -L "$INSTALL_DIR/config/collector.yaml" ]; then
    fail "Symlink in $INSTALL_DIR/config; die vorhandene Konfiguration wird nicht übernommen."
  fi
else
  existing_targets+=("$INSTALL_DIR")
fi
for target in "${existing_targets[@]}"; do
  if [ -e "$target" ] || [ -L "$target" ]; then
    fail "Ziel existiert bereits; es wird nichts überschrieben: $target"
  fi
done

ACCOUNT_CREATED=false
if [ "$REINSTALL" = true ]; then
  printf 'Reste einer Deinstallation gefunden: %s\n' "$INSTALL_DIR"
  if [ -f "$INSTALL_DIR/config/collector.yaml" ]; then
    printf 'Die vorhandene collector.yaml wird unverändert übernommen.\n'
  fi
elif getent passwd "$SERVICE_USER" >/dev/null 2>&1 || getent group "$SERVICE_GROUP" >/dev/null 2>&1; then
  fail "Benutzer oder Gruppe $SERVICE_USER existiert bereits; dieser Installer ist nur für frische Installationen."
fi

printf 'Installiere MediaMTX Monitor auf %s (%s/%s -> linux_%s).\n' \
  "$OS_NAME" "$DEB_ARCH" "$MACHINE_ARCH" "$MEDIAMTX_ARCH"

export DEBIAN_FRONTEND=noninteractive
apt_update || fail "apt-get update fehlgeschlagen."
# Installiert fehlende Pakete und aktualisiert vorhandene; geänderte
# Konfigurationsdateien (etwa der Redis-Konfiguration) bleiben erhalten.
apt-get install -y --no-install-recommends \
  -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold \
  -o DPkg::Lock::Timeout="$APT_LOCK_TIMEOUT" \
  ca-certificates \
  coreutils \
  curl \
  ffmpeg \
  hostname \
  passwd \
  python3 \
  python3-venv \
  redis-server \
  rsync \
  tar \
  util-linux

if [ "$INSTALL_MODE" = fresh ]; then
TEMP_DIR=$(mktemp -d)
trap 'rm -rf -- "$TEMP_DIR"' EXIT

ARCHIVE="mediamtx_v${MEDIAMTX_VERSION}_linux_${MEDIAMTX_ARCH}.tar.gz"
RELEASE_BASE="https://github.com/bluenviron/mediamtx/releases/download/v${MEDIAMTX_VERSION}"

printf 'Lade MediaMTX v%s für linux_%s herunter.\n' "$MEDIAMTX_VERSION" "$MEDIAMTX_ARCH"
curl --fail --location --proto '=https' --tlsv1.2 \
  --output "$TEMP_DIR/$ARCHIVE" \
  "$RELEASE_BASE/$ARCHIVE" || \
  fail "Release v$MEDIAMTX_VERSION oder Architekturarchiv $ARCHIVE wurde nicht gefunden."
curl --fail --location --proto '=https' --tlsv1.2 \
  --output "$TEMP_DIR/checksums.sha256" \
  "$RELEASE_BASE/checksums.sha256" || \
  fail "Die offizielle Prüfsummendatei für Release v$MEDIAMTX_VERSION wurde nicht gefunden."

EXPECTED_CHECKSUM=$(awk -v archive="$ARCHIVE" '
  $2 == archive || $2 == "*" archive { print; found++ }
  END { if (found != 1) exit 1 }
' "$TEMP_DIR/checksums.sha256") || fail "Keine eindeutige offizielle SHA-256-Prüfsumme für $ARCHIVE gefunden."
(
  cd "$TEMP_DIR"
  printf '%s\n' "$EXPECTED_CHECKSUM" | sha256sum --check --status -
) || fail "SHA-256-Prüfung für $ARCHIVE fehlgeschlagen."
printf 'SHA-256-Prüfung erfolgreich.\n'

install -d -m 0755 "$TEMP_DIR/extract"
tar -xzf "$TEMP_DIR/$ARCHIVE" -C "$TEMP_DIR/extract" mediamtx mediamtx.yml || \
  fail "Das geprüfte Release-Archiv enthält nicht die erwarteten Dateien mediamtx und mediamtx.yml."
[ -x "$TEMP_DIR/extract/mediamtx" ] || fail "Das MediaMTX-Archiv enthält kein ausführbares Binary."
# shellcheck disable=SC2015 # fail soll bei jeder fehlgeschlagenen Prüfung greifen.
[ -f "$TEMP_DIR/extract/mediamtx.yml" ] && [ -r "$TEMP_DIR/extract/mediamtx.yml" ] || \
  fail "Das MediaMTX-Archiv enthält keine lesbare mediamtx.yml."

python3 - \
  "$TEMP_DIR/extract/mediamtx.yml" \
  "$SCRIPT_DIR/config/monitor-preview-path.yml" \
  "$TEMP_DIR/mediamtx.yml" "$MEDIAMTX_API_PORT" "$MEDIAMTX_WEBRTC_PORT" <<'PY' || \
  fail "Die gewählte MediaMTX-Version konnte nicht sicher automatisch ergänzt werden."
from pathlib import Path
import re
import sys

source_path = Path(sys.argv[1])
preview_path = Path(sys.argv[2])
output_path = Path(sys.argv[3])

text = source_path.read_text(encoding="utf-8")
preview = preview_path.read_text(encoding="utf-8").rstrip("\n")

if re.search(r"(?m)^paths\s*:", preview) or "all_others:" in preview:
    raise SystemExit("Der Preview-Ausschnitt darf weder paths: noch all_others: enthalten.")
if "__preview__" not in preview:
    raise SystemExit("Der Preview-Ausschnitt enthält keine __preview__-Regel.")

settings = {"api": "true", "rtsp": "true", "webrtc": "true",
            "apiAddress": f'"127.0.0.1:{sys.argv[4]}"', "apiEncryption": "false",
            "webrtcAddress": f'":{sys.argv[5]}"', "webrtcEncryption": "false"}
for key, value in settings.items():
    matches = list(re.finditer(rf"(?m)^{key}\s*:[^\n]*$", text))
    if len(matches) != 1:
        raise SystemExit(f"Erwartet wurde genau ein globaler Parameter {key}, gefunden: {len(matches)}")
    match = matches[0]
    line = match.group(0)
    comment = ""
    if "#" in line:
        comment = " " + line.split("#", 1)[1].strip()
        comment = " #" + comment.lstrip()
    text = text[:match.start()] + f"{key}: {value}{comment}" + text[match.end():]

paths_matches = list(re.finditer(r"(?m)^paths\s*:[^\n]*$", text))
all_others_matches = list(re.finditer(r"(?m)^  all_others\s*:[^\n]*$", text))
preview_matches = list(re.finditer(r"__preview__", text))
if len(paths_matches) != 1:
    raise SystemExit(f"Erwartet wurde genau ein Abschnitt paths:, gefunden: {len(paths_matches)}")
if len(all_others_matches) != 1:
    raise SystemExit(f"Erwartet wurde genau ein Eintrag all_others:, gefunden: {len(all_others_matches)}")
if preview_matches:
    raise SystemExit("Die offizielle Konfiguration enthält bereits eine __preview__-Regel.")

insert_at = all_others_matches[0].start()
text = text[:insert_at] + preview + "\n\n" + text[insert_at:]

for key in ("api", "rtsp", "webrtc"):
    if len(re.findall(rf"(?m)^{key}: true(?:\s*(?:#.*)?)?$", text)) != 1:
        raise SystemExit(f"Der ergänzte Parameter {key} ist nicht eindeutig true.")
if len(re.findall(r"(?m)^paths\s*:[^\n]*$", text)) != 1:
    raise SystemExit("Die ergänzte Konfiguration enthält nicht genau einen Abschnitt paths:.")
if len(re.findall(r"(?m)^  all_others\s*:[^\n]*$", text)) != 1:
    raise SystemExit("Die ergänzte Konfiguration enthält nicht genau einen Eintrag all_others:.")
if len(re.findall(r"__preview__", text)) != 1:
    raise SystemExit("Die ergänzte Konfiguration enthält nicht genau eine __preview__-Regel.")

output_path.write_text(text, encoding="utf-8")
PY
fi

if [ "$INSTALL_MODE" = fresh ]; then
  "$TEMP_DIR/extract/mediamtx" "--validate-conf=$TEMP_DIR/mediamtx.yml" >/dev/null || \
    fail "Die erzeugte MediaMTX-Konfiguration wurde von MediaMTX abgelehnt."
  printf 'MediaMTX-Konfigurationsvalidierung erfolgreich.\n'
fi

python3 "$SCRIPT_DIR/bin/check_reuse_config.py" --validate-urls "$MEDIAMTX_API_URL" "$MEDIAMTX_WEBRTC_URL" || fail "Ungültige Endpoint-Konfiguration."

getent group "$SERVICE_GROUP" >/dev/null 2>&1 || groupadd --system "$SERVICE_GROUP"
if getent passwd "$SERVICE_USER" >/dev/null 2>&1; then
  printf 'Dienstkonto %s wird übernommen.\n' "$SERVICE_USER"
else
  useradd \
    --system \
    --gid "$SERVICE_GROUP" \
    --no-create-home \
    --home-dir "$INSTALL_DIR" \
    --shell /usr/sbin/nologin \
    "$SERVICE_USER"
  ACCOUNT_CREATED=true
fi

install -d -m 0755 /usr/local/bin /usr/local/etc
if [ "$INSTALL_MODE" = fresh ]; then
  install -o root -g root -m 0755 "$TEMP_DIR/extract/mediamtx" "$MEDIAMTX_BIN"
fi
install -o root -g root -m 0755 "$SCRIPT_DIR/mediamtx-monitor" "$MONITOR_CLI"
if [ "$INSTALL_MODE" = fresh ]; then
  install -o root -g root -m 0644 "$TEMP_DIR/mediamtx.yml" "$MEDIAMTX_CONFIG"
fi

install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" -m 0755 "$INSTALL_DIR"
install -d -m 0755 \
  "$INSTALL_DIR/bin" \
  "$INSTALL_DIR/config" \
  "$INSTALL_DIR/static" \
  "$INSTALL_DIR/static/css" \
  "$INSTALL_DIR/static/js"
install -m 0644 "$SCRIPT_DIR"/bin/*.py "$INSTALL_DIR/bin/"
KEEP_CONFIG=false
if [ "$REINSTALL" = true ] && [ -f "$INSTALL_DIR/config/collector.yaml" ]; then
  KEEP_CONFIG=true
else
  install -m 0644 "$SCRIPT_DIR/config/collector.yaml" "$INSTALL_DIR/config/collector.yaml"
fi
[ "$KEEP_CONFIG" = true ] || python3 - "$INSTALL_DIR/config/collector.yaml" "$MEDIAMTX_API_URL" "$MEDIAMTX_WEBRTC_URL" <<'PY'
from pathlib import Path
import json
import re
import sys
path = Path(sys.argv[1])
text = path.read_text()
text, count = re.subn(r'(?m)^api_base_url:.*$', lambda _: 'api_base_url: ' + json.dumps(sys.argv[2].rstrip('/')), text)
if count != 1:
    raise SystemExit("Monitor-Vorlage enthält keinen eindeutigen api_base_url.")
text, count = re.subn(r'(?m)^webrtc_base_url:.*$', lambda _: 'webrtc_base_url: ' + json.dumps(sys.argv[3].rstrip('/')), text)
if count != 1:
    raise SystemExit("Monitor-Vorlage enthält keinen eindeutigen webrtc_base_url.")
path.write_text(text)
PY
install -m 0644 "$SCRIPT_DIR/requirements.txt" "$INSTALL_DIR/requirements.txt"
install -m 0644 "$SCRIPT_DIR/VERSION" "$INSTALL_DIR/VERSION"
write_build_info "$INSTALL_DIR/REVISION"
install -m 0644 "$SCRIPT_DIR/static/index.html" "$INSTALL_DIR/static/index.html"
install -m 0644 "$SCRIPT_DIR"/static/css/*.css "$INSTALL_DIR/static/css/"
install -m 0644 "$SCRIPT_DIR"/static/js/*.js "$INSTALL_DIR/static/js/"
# Nur die eigenen Dateien; fremde Reste einer Deinstallation bleiben unverändert.
chown "$SERVICE_USER:$SERVICE_GROUP" "$INSTALL_DIR" "$INSTALL_DIR/config" "$INSTALL_DIR/config/collector.yaml"
chown -R "$SERVICE_USER:$SERVICE_GROUP" "$INSTALL_DIR/bin" "$INSTALL_DIR/static" \
  "$INSTALL_DIR/requirements.txt" "$INSTALL_DIR/VERSION"
[ ! -e "$INSTALL_DIR/REVISION" ] || chown "$SERVICE_USER:$SERVICE_GROUP" "$INSTALL_DIR/REVISION"

runuser -u "$SERVICE_USER" -- env HOME="$INSTALL_DIR" python3 -m venv "$INSTALL_DIR/venv"
runuser -u "$SERVICE_USER" -- env HOME="$INSTALL_DIR" "$INSTALL_DIR/venv/bin/python" -m pip install \
  --disable-pip-version-check \
  -r "$INSTALL_DIR/requirements.txt"

# root führt den Uninstaller aus; er gehört deshalb root, nicht dem Dienstkonto.
install -o root -g root -m 0755 "$SCRIPT_DIR/uninstall.sh" "$INSTALL_DIR/uninstall.sh"
if [ "$ACCOUNT_CREATED" = true ]; then
  "$INSTALL_DIR/uninstall.sh" --write-marker "$INSTALL_DIR" --account-created
else
  "$INSTALL_DIR/uninstall.sh" --write-marker "$INSTALL_DIR" --previous "$MARKER"
fi
if [ "$KEEP_CONFIG" = true ]; then
  runuser -u "$SERVICE_USER" -- "$INSTALL_DIR/venv/bin/python" "$INSTALL_DIR/bin/config_check.py" \
    --standard "$INSTALL_DIR/config/collector.yaml" >/dev/null || \
    fail "Die übernommene collector.yaml ist ungültig; Details: mediamtx-monitor --check"
fi

for unit in mediamtx-api.service mediamtx-collector.service mediamtx-system.service; do
  install -m 0644 "$SCRIPT_DIR/systemd/$unit" "$SERVICE_DIR/$unit"
done
if [ "$INSTALL_MODE" = fresh ]; then
  install -m 0644 "$SCRIPT_DIR/systemd/mediamtx.service" "$SERVICE_DIR/mediamtx.service"
fi

systemctl daemon-reload
systemctl enable --now redis-server.service
if [ "$INSTALL_MODE" = fresh ]; then
  systemctl enable --now mediamtx.service
fi
systemctl enable --now \
  mediamtx-api.service \
  mediamtx-collector.service \
  mediamtx-system.service

services=(
  redis-server.service
  mediamtx-api.service
  mediamtx-collector.service
  mediamtx-system.service
)
if [ "$INSTALL_MODE" = fresh ]; then
  services=(redis-server.service mediamtx.service mediamtx-api.service mediamtx-collector.service mediamtx-system.service)
fi
for service in "${services[@]}"; do
  if systemctl is-active --quiet "$service"; then
    printf 'Dienst aktiv: %s\n' "$service"
  else
    fail "Dienst ist nach der Installation nicht aktiv: $service"
  fi
done

MONITOR_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
[ -n "$MONITOR_IP" ] || MONITOR_IP="127.0.0.1"

printf '\nInstallation abgeschlossen.\n'
printf 'Betriebssystem: %s\n' "$OS_NAME"
printf 'Architektur: dpkg=%s, uname=%s, MediaMTX=linux_%s\n' \
  "$DEB_ARCH" "$MACHINE_ARCH" "$MEDIAMTX_ARCH"
if [ "$INSTALL_MODE" = fresh ]; then
  printf 'MediaMTX: v%s\n' "$MEDIAMTX_VERSION"
else
  printf 'MediaMTX: vorhandene Installation wiederverwendet\n'
fi
printf 'Monitor: http://%s:8080/\n' "$MONITOR_IP"

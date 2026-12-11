#!/usr/bin/env bash
# Ende-zu-Ende-Prüfung mit echten FFmpeg-Sendern, nur in einer Testinstanz.
#
# Veröffentlicht RTMP (Bild und Ton, nur Bild), SRT und RTSP (Bild und Ton)
# und einen RTMP-Leser in die lokale MediaMTX-Instanz und vergleicht für jeden
# Pfad MediaMTX (/v3/paths/get) mit der Monitor-API (/api/streams):
# available, online, Quelltyp, Spuren und Leser. Danach wird der RTMP-Sender
# beendet und neu verbunden. Exit 0 nur, wenn beide Seiten jedes Mal
# übereinstimmen. Erzeugt Testpfade in MediaMTX: nie auf einer Produktions-
# instanz ausführen.
#
# Aufruf: devtools/e2e-streams.sh --test-instance
set -euo pipefail

if [[ "${1:-}" != "--test-instance" ]]; then
  printf 'Nur in einer isolierten Testinstanz: %s --test-instance\n' "$0" >&2
  exit 2
fi
for command in ffmpeg curl python3; do
  command -v "$command" > /dev/null || { printf 'Fehlt: %s\n' "$command" >&2; exit 2; }
done

MEDIAMTX_API="${MEDIAMTX_API:-http://127.0.0.1:9997}"
MONITOR_API="${MONITOR_API:-http://127.0.0.1:8080}"
# Leser über eine Nicht-Loopback-Adresse: Loopback-Leser blendet der Monitor aus.
READER_HOST="${READER_HOST:-$(hostname -I | cut -d' ' -f1)}"
SUFFIX="$$"
WORK="$(mktemp -d)"
declare -A PIDS=()

# shellcheck disable=SC2317  # wird über trap aufgerufen
cleanup() {
  for pid in "${PIDS[@]}"; do kill "$pid" 2> /dev/null || true; done
  rm -rf "$WORK"
}
trap cleanup EXIT

VIDEO=(-re -f lavfi -i testsrc2=size=640x360:rate=25)
AUDIO=(-f lavfi -i sine=frequency=1000:sample_rate=48000)
ENCODE=(-c:v libx264 -preset ultrafast -tune zerolatency -g 50 -b:v 1M)

start() {  # name, then ffmpeg arguments
  local name="$1"
  shift
  ffmpeg -nostdin -loglevel error "$@" > "$WORK/$name.log" 2>&1 < /dev/null &
  PIDS[$name]=$!
}

publish_rtmp_av() {
  start rtmp-av "${VIDEO[@]}" "${AUDIO[@]}" "${ENCODE[@]}" -c:a aac \
    -f flv "rtmp://127.0.0.1:1935/e2e-rtmp-av-$SUFFIX"
}

# Vergleicht die genannten Pfade; erwartet „present“ oder „absent“.
compare() {
  local expect="$1"
  shift
  python3 - "$MEDIAMTX_API" "$MONITOR_API" "$expect" "$@" << 'EOF'
import json, sys, urllib.error, urllib.request

mediamtx, monitor, expect, names = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]

def get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise

streams = {s.get("name"): s for s in get(f"{monitor}/api/streams").get("streams", [])}
failed = False
for name in names:
    native = get(f"{mediamtx}/v3/paths/get/{name}")
    shown = streams.get(name)
    def view(path):
        if not path or not (path.get("available") and path.get("online")):
            return "nicht verfügbar"
        return (f"verfügbar, {(path.get('source') or {}).get('type')}, "
                f"{'+'.join(path.get('tracks') or [])}, Leser {len(path.get('readers') or [])}")
    ok = view(native) == view(shown) and (view(native) != "nicht verfügbar") == (expect == "present")
    failed |= not ok
    print(f"{'OK  ' if ok else 'FEHL'} {name}: MediaMTX {view(native)} | Monitor {view(shown)}")
sys.exit(1 if failed else 0)
EOF
}

publish_rtmp_av
start rtmp-video "${VIDEO[@]}" "${ENCODE[@]}" -an \
  -f flv "rtmp://127.0.0.1:1935/e2e-rtmp-video-$SUFFIX"
start srt-av "${VIDEO[@]}" "${AUDIO[@]}" "${ENCODE[@]}" -c:a aac \
  -f mpegts "srt://127.0.0.1:8890?streamid=publish:e2e-srt-av-$SUFFIX&pkt_size=1316"
start rtsp-av "${VIDEO[@]}" "${AUDIO[@]}" "${ENCODE[@]}" -c:a aac \
  -f rtsp -rtsp_transport tcp "rtsp://127.0.0.1:8554/e2e-rtsp-av-$SUFFIX"
sleep 4
start reader -i "rtmp://$READER_HOST:1935/e2e-rtmp-av-$SUFFIX" -f null -
sleep 8

ALL=("e2e-rtmp-av-$SUFFIX" "e2e-rtmp-video-$SUFFIX" "e2e-srt-av-$SUFFIX" "e2e-rtsp-av-$SUFFIX")
status=0
printf '== Sender aktiv\n'
compare present "${ALL[@]}" || status=1

kill "${PIDS[rtmp-av]}" "${PIDS[reader]}" 2> /dev/null || true
sleep 6
printf '== RTMP-Sender beendet\n'
compare absent "e2e-rtmp-av-$SUFFIX" || status=1

publish_rtmp_av
sleep 8
printf '== RTMP-Sender neu verbunden\n'
compare present "e2e-rtmp-av-$SUFFIX" || status=1

exit "$status"

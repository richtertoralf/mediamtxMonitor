# Troubleshooting

Die folgenden Prüfungen verändern keine Konfiguration. Befehle mit `sudo` sind
nur für Status und Logs vorgesehen.

## Dienststatus

```bash
systemctl is-active mediamtx
systemctl is-active redis-server
systemctl is-active mediamtx-api
systemctl is-active mediamtx-collector
systemctl is-active mediamtx-system
```

`mediamtx-monitor --status` fasst Dienste, Redis und Datenalter zusammen und
endet mit 0, 1 oder 2 ([Rückgabecodes](INSTALLATION.md#betriebsstatus-anzeigen)).
Ein Monitor-Dienst, der mit Exit 2 endet und `failed` bleibt, hat eine
fehlende oder ungültige `collector.yaml`; systemd startet ihn nicht erneut.
`mediamtx-monitor --check` nennt den Fehler, danach den Dienst mit
`sudo systemctl restart <dienst>` starten.

MediaMTX und Monitor laufen auf derselben Maschine als getrennte systemd-Dienste:
`mediamtx.service` ist der Streamingserver, die drei Monitor-Dienste laufen als
`mediamtxmon`. Ein MediaMTX-Ausfall darf den Collector nicht beenden; dessen Daten
werden bei fehlgeschlagenen Abfragen nicht durch einen künstlich leeren Snapshot
ersetzt. Ein Monitor-Ausfall unterbricht vorhandene MediaMTX-Streams auf dieser
Maschine nicht.

## Journal-Logs

```bash
sudo journalctl -u mediamtx -n 100 --no-pager
sudo journalctl -u mediamtx-api -n 100 --no-pager
sudo journalctl -u mediamtx-collector -n 100 --no-pager
sudo journalctl -u mediamtx-system -n 100 --no-pager
sudo journalctl -u redis-server -n 100 --no-pager
```

Live verfolgen:

```bash
sudo journalctl -u mediamtx-collector -f
```

Der Collector protokolliert Zustandswechsel, nicht jeden Erfassungszyklus:
`Pfad <name> bereit (Quelle <typ>)` und `Pfad <name> nicht mehr bereit`
(bereit heißt: MediaMTX meldet `available` und `online`; nach einem Start
einmal für alle laufenden Pfade), eine Warnung, wenn länger als die Gültigkeit
eines Snapshots (drei Erfassungsintervalle) keiner geschrieben wurde, und
`Snapshot wieder aktuell nach … s` mit der Dauer der Lücke. Während MediaMTX
nicht erreichbar ist, bleibt der Pfadzustand unbekannt; die Wechsel erscheinen
mit der ersten erfolgreichen Abfrage. Fehlgeschlagene Abfragen erscheinen
zusätzlich als Warnung.

## Offene Ports

```bash
sudo ss -lntup | grep -E ':8554|:1935|:8888|:8889|:8890|:9997|:8080|:6379'
```

Standardports von MediaMTX: RTSP 8554, RTMP 1935, HLS 8888, WebRTC 8889, SRT
8890 und Control API 9997. Port 8080 gehört zum Monitor, 6379 zu Redis.

## Control API

```bash
curl -fsS http://127.0.0.1:9997/v3/paths/list | python3 -m json.tool
```

Ein Verbindungsfehler betrifft MediaMTX oder dessen Konfiguration. Der Collector
kann trotzdem aktiv bleiben und den Verbindungsversuch wiederholen.

## Redis

```bash
redis-cli -h 127.0.0.1 -p 6379 PING
```

Erwartet wird `PONG`. Die drei Monitor-Dienste starten `redis-server.service`
mit (`Wants=`), hängen aber nicht von dessen Lauf ab: Ein Stopp oder Absturz
von Redis beendet sie nicht. Während des Ausfalls schreiben Collector und
Systemmonitor nichts und protokollieren Redis-Fehler; `/api/streams` antwortet
mit HTTP 500. Läuft Redis wieder, verbinden sich alle drei ohne Neustart neu;
Collector und Systemmonitor schreiben spätestens im nächsten Erfassungsintervall
frische Daten. Ist Redis beim Start eines Dienstes nicht erreichbar, beendet er
sich mit einem Fehler, und systemd startet ihn nach 5 s erneut. MediaMTX bleibt
unabhängig.

Stand und Frische, wie lesende Anwendungen sie sehen (Default-Namespace):

```bash
redis-cli -h 127.0.0.1 -p 6379 GET mediamtx-monitor:node:local:streams:latest:meta \
  | python3 -m json.tool
```

Liegt `valid_until` in der Vergangenheit, schreibt der Collector nicht mehr.
`sections.forwards.status` `incomplete` zeigt fehlgeschlagene
Forward-Abfragen; die betroffenen Pfade tragen `forward_observation.status`
`error`. Felder: [Redis-Vertrag](ARCHITECTURE.md#redis-vertrag-für-lesende-konsumenten).

## Monitor-API

```bash
curl -fsS http://127.0.0.1:8080/api/streams | python3 -m json.tool
```

Für die Diagnose sind drei Fälle zu unterscheiden:

1. **Kein Snapshot vorhanden:** Vor dem ersten erfolgreichen Collector-Lauf
   liefert die API eine leere Streamliste und `collected_at` ist `null`.
2. **Erfolgreicher leerer Snapshot:** MediaMTX wurde erfolgreich abgefragt,
   meldet aber keine sichtbaren Streams. Die Streamliste ist leer und
   `collected_at` enthält den Zeitpunkt dieses erfolgreichen Collector-Laufs.
3. **Früher erfolgreicher Snapshot, aktuelle Abfrage fehlgeschlagen:** Der
   Collector überschreibt den letzten erfolgreichen Snapshot und dessen
   `collected_at` nicht. Dashboard und API können deshalb weiterhin Streams
   zeigen, deren Datenalter zunimmt. Diese Anzeige ist veraltet beziehungsweise
   stale, nicht automatisch leer.

Bei einer leeren oder unerwartet unveränderten Anzeige deshalb immer
`collected_at` beziehungsweise das im Dashboard angezeigte Datenalter gemeinsam
mit den Collector-Logs und der Erreichbarkeit der Control API prüfen.

Das Kopfband des Dashboards zeigt, wo eine Störung liegt:

| Anzeige rechts im Kopfband | Bedeutung |
|---|---|
| `Daten aktuell · … s`, neutral (ab 3 s bernstein) | frischer Stand |
| `Keine aktuellen Daten · seit … s`, bernstein | Server liefert nur einen alten Stand: Collector, MediaMTX oder Redis prüfen |
| `Verbindung zum Monitor unterbrochen seit …`, rot | Browser erreicht den Monitor nicht: Netz zum Monitor oder `mediamtx-api` prüfen |
| `Monitor-API antwortet mit HTTP … seit …`, rot | Monitor erreichbar, liefert aber keine Daten, etwa bei einem Redis-Ausfall |

Auf schmalen Bildschirmen steht in den beiden roten Fällen nur `Unterbrochen`
beziehungsweise `API-Fehler · HTTP …`; den ganzen Satz nennt der Störungsblock.

In den drei gestörten Fällen sind die Streamkarten gedämpft und zeigen kein
LIVE, die Leiste „Was sendet“ zeigt „Kein aktueller Nachweis“; die Uhrzeit
bleibt die Erfassungszeit des angezeigten Stands. Ein Störungsblock unter dem
Kopfband nennt zusätzlich Grund, Zeitpunkt und die nächste Prüfung
(`mediamtx-monitor --status`). Eine Karte
mit „KEIN STREAM seit …“ bei frischem Stand bedeutet dagegen: MediaMTX meldet
den Stream nicht mehr als laufend; der Monitor arbeitet. Nach
`frontend.inactive_card_timeout_seconds` (Standard 6 min) ohne den Stream
blendet das Dashboard die Karte aus; kehrt der Stream zurück, erscheint sie
wieder ([Dashboard](ARCHITECTURE.md#dashboard)).

Die Felder der Antwort beschreibt [ARCHITECTURE.md](ARCHITECTURE.md#http-api).

## RTSP-Teststream

Dieser Test erzeugt lokal ein synthetisches Bild. Mit `Ctrl-C` beenden:

```bash
ffmpeg -re -f lavfi -i testsrc=size=1280x720:rate=25 \
  -c:v libx264 -tune zerolatency -f rtsp \
  rtsp://127.0.0.1:8554/rtsp-test
```

Danach muss `rtsp-test` in `/v3/paths/list` erscheinen.

## SRT-Test

Dieser lokale Test wird ebenfalls mit `Ctrl-C` beendet:

```bash
ffmpeg -re -f lavfi -i testsrc=size=1280x720:rate=25 \
  -c:v libx264 -f mpegts \
  'srt://127.0.0.1:8890?streamid=publish:srt-test'
```

Danach muss `srt-test` in `/v3/paths/list` erscheinen. Bei einem externen
Encoder müssen Zielport und MediaMTX-Stream-ID entsprechend gesetzt sein.

## SRT-Stream steht etwa alle 72 Minuten

Steht ein per SRT empfangener Stream regelmäßig für mehrere Sekunden
(beobachtet bis rund 30 s), obwohl weiter Daten ankommen, ist das ein Fehler
in MediaMTX v1.21.4 bis v1.22.1: Der Zeitzähler einer SRT-Verbindung läuft
alle 71,6 min über, danach hält MediaMTX Pakete zurück und gibt sie
gesammelt weiter. MediaMTX v1.23.0 behebt ihn
([Release v1.23.0](https://github.com/bluenviron/mediamtx/releases/tag/v1.23.0),
„Fix periodic stalls for long-running SRT readers“). Abhilfe: MediaMTX
aktualisieren ([Version und Upgrade](INSTALLATION.md#version-und-upgrade)).

## RTMP-Test

Dieser lokale Test sendet Bild und Ton; er wird mit `Ctrl-C` beendet:

```bash
ffmpeg -re -f lavfi -i testsrc=size=1280x720:rate=25 \
  -f lavfi -i sine=frequency=1000:sample_rate=48000 \
  -c:v libx264 -tune zerolatency -c:a aac -f flv \
  rtmp://127.0.0.1:1935/rtmp-test
```

Danach muss `rtmp-test` in `/v3/paths/list` erscheinen.

Erscheint ein RTMP-Stream eines externen Encoders nicht oder nur kurz, obwohl
der Encoder sendet, hat meist MediaMTX die Verbindung beendet; der Monitor
zeigt, was MediaMTX meldet. Den Grund nennt das MediaMTX-Journal
(`journalctl -u mediamtx`):

- `received a packet for audio track 0, but track is not set up`: Der Encoder
  kündigt seine Tonspur erst nach der kurzen Spurerkennung zu Beginn der
  Verbindung an (bei MediaMTX 1.21 und 1.22 sind das 2 s). MediaMTX hat den
  Stream nur mit Bild eingerichtet und trennt beim ersten Tonpaket. Abhilfe
  liegt im Encoder: Ton von Anfang an senden oder ganz abschalten.
- `closed: terminated` kurz nach einem neuen `is publishing to path`: Ein
  weiterer Sender hat denselben Pfad übernommen. Pro Pfad darf nur ein
  Encoder senden.

## Vorschaufehler

Eine Vorschau startet nur, wenn auf der Streamkarte „Vorschau anzeigen“
angehakt ist; das Öffnen des Dashboards startet keinen Transcoder. Beim
Anhaken erzeugt MediaMTX den Pfad `__preview__/<stream>` und startet FFmpeg;
mehrere Betrachter desselben Streams teilen sich diesen Transcoder. Ohne Leser
beendet MediaMTX ihn nach `runOnDemandCloseAfter` (20 s). „Vorschau-Transcoder“
in der Systemanzeige zählt die aktiven `__preview__`-Pfade. Was die Vorschau
braucht, steht unter
[Voraussetzungen der Vorschau](INSTALLATION.md#voraussetzungen-der-vorschau).

Die Meldung in der Vorschaufläche nennt die Stelle, an der es hakt. Meldungen
auf Deutsch stammen vom Monitor, englische von MediaMTX:

| Meldung | Ursache | Abhilfe |
|---|---|---|
| „Dieser Browser erreicht MediaMTX nicht unter …“, 0 Transcoder | Adresse falsch oder TCP 8889 gesperrt; MediaMTX hat keine Anfrage erhalten | Die Meldung nennt, ob MediaMTX unter dem Host des Dashboards antwortet: dann `webrtc_base_url` leeren, sonst den Port für diesen Weg freigeben |
| „Der Browser blockiert die Vorschau“ | Dashboard über HTTPS, Vorschau über HTTP | `webrtc_base_url` auf eine HTTPS-Adresse setzen |
| „Keine Vorschau-Adresse“ | WebRTC abgeschaltet oder MediaMTX nicht erreichbar | `mediamtx-monitor --status` |
| „MediaMTX verlangt für die Vorschau eine Anmeldung“, `authentication error` | Betrachter dürfen `__preview__/…` nicht lesen | Leserecht in `authInternalUsers` ergänzen |
| `stream not found` | Vorschauregel fehlt in der `mediamtx.yml` | Regel aus `config/monitor-preview-path.yml` unter `paths:` einfügen |
| `source of path '__preview__/…' has timed out` nach etwa 15 s | FFmpeg fehlt, scheitert oder darf lokal nicht lesen oder senden | Log von MediaMTX: `401 Unauthorized` bedeutet fehlendes Recht für `127.0.0.1` |
| `peer connection closed` nach etwa 15 s, sonst schwarz, Transcoder läuft | Das Bild kommt nicht durch: UDP 8189 gesperrt oder keine erreichbare Adresse | Port freigeben, hinter NAT `webrtcAdditionalHosts` setzen; ohne UDP `webrtcLocalTCPAddress` |

Auf dem Server prüfen:

```bash
mediamtx-monitor --status      # Adresse der Vorschau, WebRTC, Vorschauregel
sudo ss -lntup | grep -E ':(8889|8189) '
ffmpeg -hide_banner -encoders 2>/dev/null | grep libx264
sudo journalctl -u mediamtx -n 100 --no-pager
```

Vom Rechner des Betrachters aus zeigt `curl`, ob der Verbindungsaufbau
möglich wäre, ohne einen Transcoder zu starten (`200` erreichbar, `401`
Anmeldung nötig, keine Antwort: Adresse oder Firewall):

```bash
curl -m 5 -o /dev/null -w '%{http_code}\n' http://<Host>:8889/__preview__/<Stream>/
```

Den UDP-Port prüft das nicht; ein gesperrter zeigt sich erst im Browser.

## CPU-Anzeige und Hinweise

„CPU-Auslastung“ bezieht sich auf alle logischen Kerne („von n vCPU“). Je Kern
zählt alles außer Idle und I/O-Wait als belegt. Steal-Zeit ist darin enthalten
und wird getrennt gezeigt: Die VM wollte rechnen, der Host gab ihr die Zeit
nicht. „CPU-Druck (PSI)“ stammt aus `/proc/pressure/cpu` (`some`, Anteil der
Zeit, in der Prozesse auf einen Kern warteten) und fehlt auf Systemen ohne PSI.
Werte je Kern, Steal und I/O-Wait gelten für das letzte Erfassungsintervall des
Systemmonitors.

Hinweise sind Erklärungen, keine Alarme. Die Schwellen stehen unter
`system_monitor` und haben diese Defaults:

| Hinweis | Bedingung | Schlüssel |
|---|---|---|
| CPU-Sättigung | jeder Kern unter 5 % idle | `saturation_idle_percent` |
| Host-Engpass | Steal im Mittel ab 10 % | `steal_hint_percent` |
| CPU-Konkurrenz | PSI `some avg10` ab 20 % | `pressure_hint_percent` |

Im Stream-Kopf markiert „Discard 60s“ die Summe der von MediaMTX verworfenen
Frames bzw. Pakete aller OUT-Verbindungen der letzten 60 s; „Forward auffällig“
zählt Forward-Ziele, die nicht `forwarding` melden oder bei `forwarding` keine
Ausgangsdaten haben.

## `auto.crt: permission denied`

Dieser Fehler weist auf eine MediaMTX-Unit hin, die
`User=mediamtxmon` oder eine andere eingeschränkte Identität enthält. Die
getestete `mediamtx.service` enthält kein `User=` und kein `Group=`; MediaMTX
läuft damit als systemd-Standardbenutzer root. Die Monitor-Dienste bleiben davon
getrennt und laufen weiterhin als `mediamtxmon`.

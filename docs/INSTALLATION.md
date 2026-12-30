# Installation und Betrieb

Ausführliche Installations- und Betriebsdokumentation zum MediaMTX Monitor.
Einstieg und Kurzfassung: [README](../README.md).

## Voraussetzungen

Der Installer ist für Debian-basierte Linux-Systeme mit apt, dpkg und systemd
vorgesehen, insbesondere Debian, Ubuntu und Raspberry Pi OS. Andere
Distributionen lehnt er ab.

| Architektur | Debian-Architektur | MediaMTX-Archiv | Hinweis |
|---|---|---|---|
| x86_64 | amd64 | `linux_amd64` | |
| aarch64 | arm64 | `linux_arm64` | auch 64-Bit-Raspberry-Pi-OS |
| ARMv7 (32 Bit) | armhf | `linux_armv7` | nicht getestet; der Installer warnt und fährt fort |
| ARMv6 (32 Bit) | armhf | `linux_armv6` | nicht getestet; der Installer warnt und fährt fort |

32-Bit-x86 (i386/i686) wird abgelehnt, weil es dafür kein MediaMTX-Archiv
gibt. Der Monitor läuft mit dem Python 3 der Distribution ab Version 3.10 in
einer eigenen venv. Einzige Voraussetzung vor der Installation ist `git`; alle
übrigen Pakete installiert der Installer nach einem eigenen `apt-get update`.
Hält ein anderer Paketmanager die apt-Sperren, etwa `unattended-upgrades` kurz
nach dem Start eines Servers, wartet der Installer bis zu 10 min darauf, statt
abzubrechen; das gilt ebenso für die [Paketpflege](#paketpflege-beim-upgrade)
beim Upgrade.

Die Laufzeit benötigt MediaMTX v1.21.0 oder neuer
([MediaMTX-Daten](MEDIAMTX_DATA.md#unterstützte-versionen)).

## Installation

`sudo ./install.sh` wählt automatisch zwischen zwei Wegen:

- **Fresh-Installation:** richtet MediaMTX (standardmäßig v1.23.0, abweichend
  mit `--mediamtx-version VERSION`) zusammen mit Redis, FFmpeg, der Python-venv
  und den Monitor-Diensten ein. Der Installer erkennt die Architektur über
  `/etc/os-release`, `dpkg --print-architecture` und `uname -m`, lädt Binary
  und vollständige `mediamtx.yml` aus demselben offiziellen Release-Archiv und
  prüft dessen SHA-256-Summe. In der `mediamtx.yml` aktiviert er API, RTSP und
  WebRTC und ergänzt ausschließlich die On-Demand-Vorschauregel
  ([Konfigurationsänderungen](#installation-aktualisierung-entfernen)). Ein
  vollständiger Fresh-Lauf ist auf Ubuntu Server 24.04 LTS (amd64) mit
  MediaMTX v1.23.0, v1.22.1 und v1.21.0 geprüft.
- **Wiederverwendung (Reuse):** Ist bereits eine vollständige
  MediaMTX-Installation vorhanden, prüft der Installer Binary, Unit und
  globale Konfiguration nur und verändert sie nicht. Control API, WebRTC und
  die `__preview__`-Regel müssen dann vorhanden und `/v3/info` erreichbar sein;
  andernfalls bricht der Installer vor jeder Änderung mit einer verständlichen
  Meldung ab. `--mediamtx-version` wird dabei nicht angewendet.

Ist der Monitor selbst schon installiert, bricht `install.sh` ab, ohne etwas
zu überschreiben; zum Aktualisieren dient
[`mediamtx-monitor --upgrade`](#version-und-upgrade). Eine vorhandene
MediaMTX-Installation aktualisieren weder der Installer noch das Upgrade des
Monitors.

### MediaMTX-Endpoints

`api_base_url` in `collector.yaml` ist die Control-API-Basis für den
Collector. `webrtc_base_url` ist die vom **Browser** erreichbare HTTP(S)-Basis
für die Vorschau und ein optionaler Override. Ist der Wert leer, verwendet
jeder Browser den Host, über den er das Dashboard geöffnet hat, mit Port und
Verschlüsselung des WebRTC-Listeners, den MediaMTX über
`/v3/config/global/get` meldet. So passt die Adresse auf einem Rechner mit
mehreren Netzen für jeden Betrachter. Eine Bind-Adresse wie `:8889`,
`0.0.0.0:8889` oder `[::]:8889` liefert dabei nur den Port, nie den Host.
Wurde das Dashboard über `localhost` geöffnet, gilt stattdessen die primäre
Adresse des Monitor-Hosts. Die Monitor-API liest den Listener beim Start;
antwortet MediaMTX dann noch nicht, holt sie das nach. Eingestellte oder
abgeleitete Basis stehen im Log (`journalctl -u mediamtx-api`), die für
Browser geltende zeigt `mediamtx-monitor --status`. Ein gesetzter Wert gilt
für alle Betrachter unverändert; ein syntaktisch ungültiger
verhindert den Dienststart; es gibt keinen stillen Rückfall auf die Ableitung.
Ein expliziter Wert ist nötig bei Reverse Proxy, TLS, abweichenden Ports oder
einer entfernten MediaMTX-Instanz.

**Fresh** erzeugt die HTTP-Control-API auf Loopback (Port 9997) und HTTP-WebRTC
auf allen Schnittstellen (Port 8889). `--mediamtx-api-port` und
`--mediamtx-webrtc-port` ändern beide Einstellungen und die
Monitor-Konfiguration gemeinsam. Die Browser-Adresse bildet der Installer aus
der ersten Host-IP; `--mediamtx-webrtc-url` setzt sie ausdrücklich, etwa bei
einem vorhandenen Proxy. Hat der Rechner mehrere Adressen, ist die erste nicht
unbedingt die, die Betrachter erreichen: dann `--mediamtx-webrtc-url` angeben
oder `webrtc_base_url` nach der Installation leeren. TLS-Zertifikate, Proxy
oder API-Authentifizierung richtet der Installer nicht ein.

**Reuse** verlangt die browserseitige WebRTC-URL ausdrücklich; die API-URL kann
ebenfalls vorgegeben werden:

```bash
sudo ./install.sh --mediamtx-api-url http://127.0.0.1:9997 \
  --mediamtx-webrtc-url https://media.example:9443
```

Ohne `--mediamtx-api-url` liest der Installer mit dem PyYAML des Systems nur
`api`, `apiAddress` und `apiEncryption` aus der MediaMTX-Datei
(`--mediamtx-config DATEI`, Standard `/usr/local/etc/mediamtx.yml`). Fehlt
PyYAML, endet die Ermittlung mit einem Hinweis auf `python3-yaml` oder die
explizite URL; vor den lesenden Vorprüfungen installiert er nichts. Die
automatische Ermittlung funktioniert nur beim direkten Dienstaufruf mit genau
dieser Binary und Datei. Environment-Dateien, `PassEnvironment`, abweichende
Prozessargumente, `MTX_API`/`MTX_APIADDRESS`/`MTX_APIENCRYPTION` im laufenden
Prozess oder nicht lesbare Dienstinformationen erfordern eine explizite URL;
der Installer rät nicht. Wildcard-Bind-Adressen werden für den lokalen Zugriff
in Loopback übersetzt.

Die YAML-Werte sind kein Beweis des Laufzeitzustands: Erst `/v3/info` prüft
Erreichbarkeit, Version und Startzeit, danach prüfen `/v3/config/global/get`
und `/v3/config/paths/list` WebRTC und die Vorschauregel. `--validate-conf`
prüft zusätzlich die Datei. MediaMTX wird nicht neu gestartet.

URLs dürfen keine Zugangsdaten, Query-Parameter oder Fragmente enthalten.
HTTPS-URLs benötigen vertrauenswürdige Zertifikate; die TLS-Prüfung wird nicht
umgangen. Ob der Browser die Vorschau tatsächlich erreicht (Firewall, NAT,
ICE), ist betrieblich zu prüfen. Die Diagnoseskripte unter `cli-tools/` lesen
die API-Adresse aus `MEDIAMTX_API_URL` (Standard `http://localhost:9997`).

### Voraussetzungen der Vorschau

Die Vorschau läuft nicht über die Monitor-API: Der Browser verbindet sich
selbst mit MediaMTX. Dass das Dashboard Streams und Messwerte zeigt, sagt
deshalb nichts über die Vorschau. Sie braucht:

| Voraussetzung | Wo |
|---|---|
| WebRTC-Listener vom Browser erreichbar, Standard TCP 8889 (Seite und Verbindungsaufbau) | Netzwerk, `webrtcAddress` |
| Medienport vom Browser erreichbar, Standard UDP 8189 (Bild) | Netzwerk, `webrtcLocalUDPAddress` |
| MediaMTX nennt dem Browser eine erreichbare Adresse für das Bild: alle Adressen seiner Schnittstellen (Standard) und die zusätzlich eingetragenen, etwa die öffentliche hinter NAT | `webrtcIPsFromInterfaces`, `webrtcAdditionalHosts` |
| `webrtc: true` und die Regel aus `config/monitor-preview-path.yml` unter `paths:` | `mediamtx.yml` |
| RTSP lokal, unverschlüsselt und über TCP: Der Transcoder liest den Stream und sendet die Vorschau über `127.0.0.1` | `rtsp`, `rtspEncryption`, `rtspTransports` |
| `ffmpeg` mit `libx264` auf dem MediaMTX-Rechner | Systempaket |
| Zugriffsrechte ohne Anmeldung (nächster Absatz) | `authInternalUsers` |

Die Vorgabe von MediaMTX erlaubt Lesen und Senden allen. Wer das einschränkt,
muss der Vorschau drei Zugriffe ohne Anmeldung lassen: Betrachter **lesen**
`__preview__/<Stream>`, der Transcoder **liest** den Stream und **sendet** auf
`__preview__/<Stream>`, beides von `127.0.0.1`. Beispiel mit einem
Beispielnetz für die Betrachter, zusätzlich zu den Einträgen für Kameras:

```yaml
authInternalUsers:
  - user: any
    ips: ["127.0.0.1", "::1"]
    permissions:
      - action: api
      - action: read
      - action: publish
  - user: any
    ips: ["192.0.2.0/24"]
    permissions:
      - action: read
        path: "~^__preview__/"
```

Der Monitor ändert die `mediamtx.yml` nicht; Einträge und ein Neuladen sind
Sache des Betreibers. Geeignete Wege durch das Netz:

| Betrachter | Netzwerk | `webrtc_base_url` |
|---|---|---|
| im selben LAN | TCP 8080, TCP 8889, UDP 8189 | leer |
| über ein VPN | dieselben Ports nur auf der VPN-Schnittstelle | leer |
| aus dem Internet | besser über VPN oder Reverse Proxy; die Monitor-Oberfläche hat keine Anmeldung | leer oder Proxy-Adresse |
| über einen Reverse Proxy mit HTTPS | Proxy vor TCP 8080 und TCP 8889; das Bild geht am Proxy vorbei über UDP 8189 | HTTPS-Adresse des Proxys vor TCP 8889 |
| über einen SSH-Tunnel oder ohne UDP | in MediaMTX `webrtcLocalTCPAddress: :8189` setzen; TCP 8080, 8889 und 8189 weiterleiten, 8189 auf denselben lokalen Port | `http://localhost:8889`, gilt dann für alle |

Bei einem HTTPS-Dashboard blockiert der Browser eine Vorschau über HTTP. Ohne
offene Ports bleibt nur die Vorschau aus; alle übrigen Funktionen des
Monitors brauchen sie nicht. Meldungen und Abhilfe:
[Vorschaufehler](TROUBLESHOOTING.md#vorschaufehler).

## Komponenten, Dienste und Ports

| Inhalt | Pfad |
|---|---|
| MediaMTX-Binary | `/usr/local/bin/mediamtx` |
| MediaMTX-Konfiguration | `/usr/local/etc/mediamtx.yml` |
| Monitor mit venv | `/opt/mediamtx-monitoring-backend` |
| Monitor-Konfiguration | `/opt/mediamtx-monitoring-backend/config/collector.yaml` |
| Verwaltungskommando | `/usr/local/bin/mediamtx-monitor` |
| systemd-Units | `/etc/systemd/system/mediamtx*.service` |

| Dienst | Benutzer | Aufgabe |
|---|---|---|
| `mediamtx.service` | root (kein `User=` in der Unit) | Streamingserver |
| `mediamtx-collector.service` | `mediamtxmon` | MediaMTX-Control-API abfragen |
| `mediamtx-system.service` | `mediamtxmon` | Systemmetriken erfassen |
| `mediamtx-api.service` | `mediamtxmon` | Dashboard und Monitor-API |
| `redis-server.service` | Distributionseinstellung | Zwischenspeicher |

MediaMTX und Monitor laufen als getrennte Dienste. Ein Ausfall von MediaMTX
beendet den Collector nicht, ein Ausfall des Monitors unterbricht keine
Streams ([Troubleshooting](TROUBLESHOOTING.md)).

Die mitgelieferte `mediamtx.service` enthält wie die
[systemd-Vorlage von MediaMTX](https://mediamtx.org/docs/features/start-on-boot)
kein `User=` und läuft damit als root. Wer MediaMTX unter einem eingeschränkten
Benutzer betreibt, muss selbst alle Rechte für Konfiguration, Zertifikate,
Aufzeichnungen, Logs, Hooks und weitere verwendete Dateien vergeben.

| Port | Funktion |
|---:|---|
| 8554 | RTSP |
| 1935 | RTMP |
| 8888 | HLS |
| 8889/TCP | WebRTC und Monitor-Vorschau: Seite und Verbindungsaufbau |
| 8189/UDP | WebRTC und Monitor-Vorschau: Bild |
| 8890 | SRT |
| 9997 | MediaMTX-Control-API |
| 8080/TCP | Dashboard und Monitor-API; HTTP ohne Authentifizierung, nicht ungeschützt öffentlich freigeben |
| 6379/TCP | Redis; nur lokal beziehungsweise in einem geschützten Netz erreichbar machen |

Die MediaMTX-Ports sind die Standardwerte von MediaMTX; maßgeblich ist die
eingesetzte `mediamtx.yml`.

## Version und Upgrade

MediaMTX und Monitor haben getrennte Versionen und getrennte Upgrade-Wege:

| Komponente | Version prüfen | Aktualisieren |
|---|---|---|
| MediaMTX | `mediamtx --version` | `sudo mediamtx --upgrade`, danach MediaMTX kontrolliert neu starten |
| MediaMTX Monitor | `mediamtx-monitor --version` | `sudo mediamtx-monitor --upgrade` |

`sudo mediamtx --upgrade` ist ein Kommando von MediaMTX selbst; der Monitor ist
daran nicht beteiligt. `sudo mediamtx-monitor --upgrade` fasst ausschließlich
die Monitor-Installation an.

MediaMTX v1.21.4 bis v1.22.1 sollte aktualisiert werden, wenn Streams per SRT
ankommen: Diese Versionen halten sie regelmäßig für Sekunden an
([Fehlersuche](TROUBLESHOOTING.md#srt-stream-steht-etwa-alle-72-minuten)).

`REVISION` neben `VERSION` beschreibt den installierten Quellstand: in der
ersten Zeile den Commit, danach `branch=<name>` und bei lokalen Änderungen
`dirty=yes`. Installer, Upgrade und Dev-Deployment schreiben sie;
`--version` und `--status` zeigen etwa `0.9.0 (0123456, main)` oder
`(0123456, feat/x, local changes)`. Installiert der Installer nicht aus einem
Git-Checkout, bleibt der Commit unbekannt.

Das Monitor-Upgrade lädt den aktuellen Stand des in `REVISION` genannten
Branches. Fehlt der Branch dort oder im Repository, nennt es das, verwendet
`main` und vermerkt diesen Branch in `REVISION`; `sudo MEDIAMTX_MONITOR_BRANCH=main mediamtx-monitor --upgrade` wählt
den Branch ausdrücklich. Es vergleicht Version und Commit mit der Installation
und aktualisiert, sobald sich eines davon unterscheidet, auch ohne
Versionserhöhung. Sind beide gleich und hat die Installation keine lokalen
Änderungen, ändert es nichts. Ein unbekannter Commit, lokale Änderungen
eines Dev-Deployments oder eine fehlende Installationsmarke
([Deinstallation](#deinstallation)) führen einmal zum Ersetzen durch den
geladenen Stand. Eine
sehr alte installierte CLI, die nur die Version vergleicht, übernimmt den
Commit-Vergleich nach einem einmaligen Aufruf der aktuellen CLI aus einem
Checkout (`sudo ./mediamtx-monitor --upgrade`).

Von 0.8.8 oder älter sind zwei Aufrufe von `sudo mediamtx-monitor --upgrade`
nötig. Der erste läuft noch mit der alten CLI und aktualisiert Programmcode,
CLI und Units. Erst der zweite, dann mit der neuen CLI, ergänzt Uninstaller und
Installationsmarke und führt die [Paketpflege](#paketpflege-beim-upgrade) aus.

Ablauf: Das Upgrade baut Programmcode und eine neue venv zunächst neben der
Installation (`…/mediamtx-monitoring-backend.upgrade-*`) und prüft dort
Abhängigkeiten, Python-Syntax und die vorhandene `collector.yaml`. Erst dann
tauscht es Programmcode, venv, `VERSION`, `REVISION`, Uninstaller,
Installationsmarke und die drei Monitor-Units aus und startet nur die Monitor-Dienste neu, die vorher liefen; gestoppte
Dienste und der Autostart bleiben unverändert. Schlägt der Austausch oder ein
Neustart fehl, stellt es den vorherigen Stand und die Dienstzustände wieder
her. Die CLI wird erst nach Erfolg ersetzt. MediaMTX und die `mediamtx.yml`
fasst es nicht an.

### Paketpflege beim Upgrade

Danach pflegt `sudo mediamtx-monitor --upgrade` die Pakete, die der Monitor
zur Laufzeit und fürs Upgrade braucht, auch wenn sich der Monitor selbst nicht
geändert hat: `redis-server`, `python3`, `python3-venv`, `ffmpeg` (Vorschau),
`rsync` und `ca-certificates`. Es führt `apt-get update` und
`apt-get install --only-upgrade` für genau diese Pakete aus: Nicht
installierte Pakete werden nicht nachinstalliert, aktuelle bleiben
unverändert, ein allgemeines Systemupgrade findet nicht statt. Geänderte
Konfigurationsdateien, etwa die Redis-Konfiguration, und die Redis-Daten
bleiben erhalten. Vorher erscheint dieser Hinweis:

```text
Note: an update of redis-server restarts Redis; Redis and the applications
using it, including this monitor, can be interrupted briefly.
```

Den Zeitpunkt bestimmt der Betreiber mit dem Aufruf. Das Upgrade startet
selbst nichts neu; den Neustart von Redis löst bei einer neuen Version das
Paket aus. Weitere Neustarts nach Paketupdates, etwa durch `needrestart`,
folgen der Einstellung des Systems. Die Monitor-Dienste verbinden sich danach
von selbst neu. Eine nicht erreichbare Paketquelle gilt als Fehler, weil sie
das fällige Update enthalten kann. Belegt ein anderer Paketmanager die
apt-Sperren, wartet die Paketpflege bis zu 10 min und meldet das einmal.
Anschließend prüft das Upgrade wie `mediamtx-monitor --status`, ob Redis
erreichbar ist und kein Monitor-Dienst ausgefallen ist, und wartet dafür bis
zu 30 s. Schlägt die Paketpflege oder diese Prüfung fehl, endet es mit einer
Fehlermeldung und ohne Erfolgsmeldung; ein schon ausgetauschtes Monitor-Programm
bleibt installiert. Ein extern angebundener Redis-Server (`redis.host`) wird
nicht verwaltet; die Prüfung fragt ihn nur ab. MediaMTX aktualisiert weiterhin
nur `sudo mediamtx --upgrade`.

Die `collector.yaml` gehört dem Betreiber und bleibt beim Upgrade unverändert,
so wie ein MediaMTX-Upgrade die lokale `mediamtx.yml` nicht durch die Vorlage
der neuen Version ersetzt. Neue Einstellungen erhalten deshalb
rückwärtskompatible Standardwerte; eine automatische Migration gibt es nicht.
Ältere Konfigurationen ohne `redis.namespace` und `node.id` erhalten zur
Laufzeit die Defaults `mediamtx-monitor:` und `local`. Die alten Snapshot-Namen
`mediamtx:streams:latest` und `mediamtx:system:latest` werden bei der
Konfigurationsauflösung in die neuen Namen übersetzt; alte Redis-Keys werden
weder gelesen noch migriert.

## Betriebsstatus anzeigen

```bash
mediamtx-monitor --status
```

`--status` beantwortet: Läuft der Monitor, bekommt er aktuelle Daten, und wo
ist das Dashboard erreichbar? Es zeigt Monitor-Version und Hostname, die
lokale Dashboard-URL samt Erreichbarkeit, mögliche Netzwerk-URLs aus den
eigenen IPv4-Adressen und `listen_port`, den Zustand der drei Dienste,
Adresse, Erreichbarkeit und Version der MediaMTX-API, die für Browser geltende
Adresse der Vorschau und ob WebRTC und Vorschauregel vorhanden sind, Adresse
und Erreichbarkeit von Redis sowie das Alter der letzten Stream- und
Systemdaten.
Netzwerk-URLs sind nur mögliche Zugänge; ob sie von außen erreichbar sind,
prüft der Befehl nicht. `0.0.0.0` erscheint nie als Browser-Ziel. Nicht
ermittelbare Werte heißen „unbekannt“ beziehungsweise „nicht prüfbar“.

Der Befehl braucht kein sudo, schreibt nichts, startet keine Dienste und
maskiert Zugangsdaten in URLs. Befunde stehen als `Fehler:` oder `Hinweis:`
am Ende; der Rückgabecode lässt sich in Skripten auswerten:

| Lage | Rückgabecode |
|---|---|
| alle Dienste laufen | 0 |
| Dienst bewusst gestoppt (`inactive`), MediaMTX-API oder Dashboard nicht erreichbar, Daten veraltet | 0 mit Hinweis |
| Redis nicht erreichbar, ein Dienst `failed` oder im Neustart | 1 |
| `collector.yaml` fehlt oder ist ungültig, oder ein Dienst endete deshalb mit Exit 2 | 2, mit „Konfiguration ungültig: mediamtx-monitor --check-config“ |

Veraltet heißt: Streams älter als dreimal das Collector-Intervall, mindestens
10 s; Systemdaten älter als dreimal das Systemmonitor-Intervall.

## Konfiguration

### Überblick und Speicherorte

`collector.yaml` konfiguriert trotz ihres Namens den ganzen Monitor:
Collector, Systemmonitor, Monitor-API und Frontend. Sie gehört dem Betreiber.
Die `mediamtx.yml` legt nur eine Fresh-Installation einmalig an; danach
verwaltet der Monitor sie nicht.

| Ort | Inhalt | Angelegt von | Geändert von |
|---|---|---|---|
| `/opt/mediamtx-monitoring-backend/config/collector.yaml` | Monitor-Konfiguration | `install.sh` als Kopie von `config/collector.yaml`, mit den ermittelten Werten für `api_base_url` und `webrtc_base_url` | Betreiber |
| `/usr/local/etc/mediamtx.yml` | MediaMTX-Konfiguration | nur Fresh-Installation | Betreiber von MediaMTX |
| Redis DB 0, `mediamtx-monitor:node:<node-id>:*` | Laufzeitzustand, keine Konfiguration | Monitor-Dienste | Monitor-Dienste |

Der Pfad der `collector.yaml` ist fest; keine Umgebungsvariable und kein
Startparameter ändert ihn.

### Einstellungen

Spalte „Standard“: gilt, wenn der Schlüssel fehlt. Spalte „Vorlage“: Wert in
`config/collector.yaml`, nur wenn er abweicht oder die Vorlage den Schlüssel
nicht enthält.

| Schlüssel | Bedeutung | Zulässige Werte | Standard | Vorlage |
|---|---|---|---|---|
| `api_base_url` | Control-API von MediaMTX für Collector und Monitor-API | Zeichenkette; der Installer verlangt eine HTTP(S)-URL ohne Zugangsdaten, Query und Fragment | `http://localhost:9997` | setzt der Installer |
| `webrtc_base_url` | vom Browser erreichbare Basis der Vorschau | leer oder `http://`/`https://` mit Host, ohne Zugangsdaten, Query und Fragment | leer: Host des Dashboards im Browser ([MediaMTX-Endpoints](#mediamtx-endpoints)) | setzt der Installer |
| `redis.host`, `redis.port` | Redis-Server | Zeichenkette; Port 1–65535 | `localhost`, `6379` | |
| `redis.namespace` | Anwendungs-Namespace | nicht leer | `mediamtx-monitor:` | |
| `redis.key` | Name des Stream-Snapshots | Zeichenkette | `streams:latest` | |
| `node.id` | Kennung der überwachten MediaMTX-Instanz | `[A-Za-z0-9._-]+` | `local` | |
| `collector.interval_seconds` | Abfragetakt der Control-API | ganze Zahl > 0 | `1` | |
| `collector.forward_refresh_seconds`, `static_source_refresh_seconds`, `output_refresh_seconds` | Takte für Weiterleitungen, statische Quellen und JSON-Ausgabe | ganze Zahl > 0 | `5` | |
| `collector.ignore_path_prefixes` | nicht angezeigte Pfade | Liste von Zeichenketten | `["__preview__/"]` | |
| `collector.output_json_path` | JSON-Kopie des Stream-Snapshots | Pfad | `/tmp/mediamtx_streams.json` | |
| `bitrate.smooth_alpha` | Glättung der Bitrate | > 0 und ≤ 1, oder `null` | `0.5` | |
| `bitrate.smooth_reference_seconds` | Bezugszeit der Glättung | Zahl > 0 | `5` | |
| `bitrate.min_dt`, `bitrate.ttl`, `bitrate.ignore_loopback` | Mindestabstand zweier Messungen (s), Lebensdauer des Zustands (s), Loopback-Verbindungen ignorieren | ≥ 0; > 0; `true`/`false` | `0.5`, `300`, `true` | nicht enthalten |
| `system_monitor.interval_seconds` | Takt der Systemmetriken | ganze Zahl > 0 | `10` | |
| `system_monitor.redis_key`, `system_monitor.output_json_path` | Snapshot-Name, JSON-Kopie | Zeichenkette, Pfad | `system:latest`, `/tmp/mediamtx_system.json` | |
| `system_monitor.saturation_idle_percent`, `steal_hint_percent`, `pressure_hint_percent` | Schwellen der CPU-Hinweise ([CPU-Anzeige](TROUBLESHOOTING.md#cpu-anzeige-und-hinweise)) | Zahl | `5`, `10`, `20` | nicht enthalten |
| `api_server.listen_host` | Bind-Adresse von Dashboard und Monitor-API | Zeichenkette | `127.0.0.1` | `0.0.0.0` (alle Schnittstellen) |
| `api_server.listen_port` | Port von Dashboard und Monitor-API | 1–65535 | `8080` | |
| `api_server.static_dir`, `api_server.index_file` | Dateien des Dashboards | Pfad, Dateiname | Installationsverzeichnis, `index.html` | |
| `logging.level` | Log-Stufe der Monitor-API | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` | `INFO` | |
| `frontend.snapshot_refresh_ms`, `frontend.streamlist_refresh_ms` | Aktualisierungstakt im Browser | ganze Zahl > 0 | `1000` | |
| `frontend.inactive_card_timeout_seconds` | Sekunden, nach denen das Dashboard die Karte eines Streams ausblendet, der nicht mehr läuft („KEIN STREAM“; [Ablauf](ARCHITECTURE.md#dashboard)) | ganze Zahl ≥ 0; `0` = unbegrenzt | `360` (6 min) | |

`redis.namespace` wird getrimmt und auf genau einen abschließenden Doppelpunkt
normalisiert; `node.id` wird getrimmt. Explizit leere oder ungültige Werte
verhindern den Dienststart. Aus beiden entsteht der Prefix aller Redis-Keys,
etwa `mediamtx-monitor:node:node-a:streams:latest` für `node.id: node-a`
([Key-Schema](ARCHITECTURE.md#key-schema)). Redis DB 0 darf mit anderen
Anwendungen geteilt werden, die eigene Namespaces verwenden.

Werte gelten in zwei Ebenen: Standard im Programm, darüber der Wert in der
Datei. Ein nicht gesetzter optionaler Schlüssel erhält den Standard; ein
Abschnitt, der kein Mapping ist, ist ein Fehler.

### Ändern und Wirksamkeit

`install.sh` setzt die beiden Endpoints, alle übrigen Werte kommen aus der
Vorlage. Danach ändert der Betreiber die Datei von Hand; eine Weboberfläche
oder einen Befehl dafür gibt es nicht:

```bash
sudo editor /opt/mediamtx-monitoring-backend/config/collector.yaml
mediamtx-monitor --check
sudo systemctl restart <betroffene Dienste>
```

Die Dienste lesen die Datei nur beim Start:

| Schlüssel bzw. Abschnitt | Neustart |
|---|---|
| `collector`, `bitrate` | `mediamtx-collector.service` |
| `api_base_url` | `mediamtx-collector.service`, `mediamtx-api.service` |
| `system_monitor` | `mediamtx-system.service`, `mediamtx-api.service` |
| `webrtc_base_url`, `api_server`, `logging`, `frontend` | `mediamtx-api.service` |
| `redis`, `node` | alle drei Dienste |

Ist die Datei nicht vorhanden, nicht lesbar oder enthält sie einen Fehler im
Sinne von `--check`, starten alle drei Dienste nicht: Sie protokollieren die
Fehler und „Prüfen mit: mediamtx-monitor --check-config“ und enden mit
Exit 2; systemd startet sie dann nicht erneut (`RestartPreventExitStatus=2`).
Warnungen verhindern keinen Start. Deshalb vor jedem Neustart prüfen. Zu sichern ist nur die `collector.yaml`; alle übrigen Dateien stellen
Upgrade oder Installer wieder her.

### Konfiguration prüfen

```bash
mediamtx-monitor --check                  # installierte Konfiguration
mediamtx-monitor --check /pfad/datei.yaml # ausdrücklich gewählte Datei
```

Die Prüfung zeigt jeden wirksamen Wert mit Herkunft (`Datei` oder `Default`)
und den Diensten, die ihn lesen, und benennt Fehler und Warnungen. Sie schreibt
nichts, startet keine Dienste, ändert MediaMTX nicht und braucht kein Netzwerk;
im Repository funktioniert sie auch mit `python3 bin/config_check.py DATEI`.
`--check-config` ist derselbe Befehl.

- **Fehler** (Rückgabecode 2): fehlende oder unlesbare Datei, ungültiges YAML,
  doppelte Schlüssel, Abschnitte, die kein Mapping sind, sowie unzulässige
  Werte (falscher Typ, Port außerhalb 1–65535, Intervalle ≤ 0, unbekannte
  Log-Stufe, ungültige `node.id` oder `webrtc_base_url`). Mit einem solchen
  Fehler starten die Dienste nicht.
- **Warnungen** (Rückgabecode 0): unbekannte Schlüssel, die die Dienste
  ignorieren. Fehlende optionale Schlüssel sind kein Fehler.
- Falsche Parameter: Rückgabecode 2. Ist die Prüfung selbst nicht möglich,
  etwa ohne Python-Umgebung der Installation: Rückgabecode 1.

### Geheimnisse und Berechtigungen

`collector.yaml` enthält keine Zugangsdaten: kein Redis-Passwort und keine
Anmeldung an der Control API. Endpoints mit Zugangsdaten lehnt der Installer
ab, ein `webrtc_base_url` mit Zugangsdaten auch der Dienst. Die Datei gehört
`mediamtxmon:mediamtxmon` mit Modus `0644`. `--check-config` maskiert
dennoch Werte von Schlüsseln, die nach Passwort, Token, Secret oder
Credential klingen, und Zugangsdaten in URLs.

Bekannte Grenzen:

- Dashboard und Monitor-API haben keine Anmeldung. Die Vorlage bindet sie an
  alle Schnittstellen (`listen_host: 0.0.0.0`); den Zugang begrenzen Firewall,
  VPN oder ein vorgeschalteter Reverse Proxy mit HTTPS und Authentifizierung.
- Die bei einer Fresh-Installation angelegte `/usr/local/etc/mediamtx.yml` ist
  für alle lokalen Konten lesbar (`root:root`, `0644`). Trägt der Betreiber
  dort Zugangsdaten oder Stream-Keys ein, sind auch diese lesbar.

### Installation, Aktualisierung, Entfernen

| Vorgang | Wirkung |
|---|---|
| `install.sh`, Fresh | legt `mediamtx.yml` aus dem offiziellen Release-Archiv an und setzt dort `api`, `rtsp`, `webrtc` (`true`), `apiAddress` (`127.0.0.1:<API-Port>`), `apiEncryption`, `webrtcAddress` (`:<WebRTC-Port>`), `webrtcEncryption` (`false`); fügt die `__preview__`-Regel vor `all_others` ein; legt `collector.yaml` an |
| `install.sh`, Reuse | ändert `mediamtx.yml` nicht; legt `collector.yaml` an |
| `install.sh` bei vorhandener Monitor-Installation | bricht ab, ohne etwas zu überschreiben |
| `install.sh` nach `--uninstall` ohne `--purge` | übernimmt `collector.yaml` und Dienstkonto unverändert ([Deinstallation](#deinstallation)) |
| Redis | `install.sh` installiert bzw. aktualisiert `redis-server` per apt und aktiviert den Dienst; `mediamtx-monitor --upgrade` aktualisiert das installierte Paket ([Paketpflege](#paketpflege-beim-upgrade)); die Redis-Konfiguration bleibt unverändert |
| `sudo mediamtx-monitor --upgrade` | `collector.yaml` bleibt unverändert; die neue Version prüft sie vorher und bricht ab, wenn sie nicht passt |
| `sudo mediamtx-monitor --uninstall` | entfernt Programm, venv, Monitor-Units und Kommando; `collector.yaml` und Dienstkonto bleiben |
| `… --uninstall --purge` | entfernt zusätzlich `collector.yaml`, die JSON-Kopien, die Installationsmarke und das vom Installer angelegte Dienstkonto |

## Deinstallation

```bash
sudo mediamtx-monitor --uninstall                 # Programm
sudo mediamtx-monitor --uninstall --purge         # zusätzlich Konfiguration, Daten, Dienstkonto
sudo mediamtx-monitor --uninstall --purge --yes   # ohne Rückfrage, etwa in Skripten
```

Ohne Checkout funktioniert dasselbe mit
`sudo /opt/mediamtx-monitoring-backend/uninstall.sh [--purge] [--yes]`, aus
einem Checkout mit `sudo ./uninstall.sh`. Der Uninstaller zeigt vorher, was er
entfernt und was bleibt, und fragt nach; `--yes` ersetzt nur diese Rückfrage.

Was zum Monitor gehört, belegt die Installationsmarke
`/opt/mediamtx-monitoring-backend/.mediamtx-monitor-install`: Installer und
Upgrade listen darin jede Datei, die sie geschrieben haben, und ob der
Installer das Dienstkonto angelegt hat. Entfernt werden nur

- die gelisteten Programmdateien (`bin`, `static`, `venv`, `requirements.txt`,
  `VERSION`, `REVISION`, `uninstall.sh`), Bytecode in `__pycache__` daneben und
  der pip-Cache `.cache/pip`, den Installation und Upgrade dort anlegen;
- die drei Monitor-Units, wenn sie auf `/opt/mediamtx-monitoring-backend`
  verweisen, und das Kommando `/usr/local/bin/mediamtx-monitor`;
- mit `--purge` zusätzlich `config/collector.yaml`, die dort unter
  `output_json_path` eingetragenen JSON-Kopien, sofern sie dem Dienstkonto
  gehören, die Installationsmarke und das Dienstkonto `mediamtxmon` samt
  Gruppe, wenn die Marke es als vom Installer angelegt ausweist. Für
  Installationen, deren Marke erst ein Upgrade geschrieben hat, ist die
  Herkunft des Kontos nicht belegt; es bleibt dann (`sudo userdel mediamtxmon`
  entfernt es von Hand).

Alles andere bleibt und wird am Ende aufgelistet: Dateien, die nicht in der
Marke stehen, Symlinks (der Uninstaller folgt keinem Symlink), Drop-ins unter
`/etc/systemd/system/<unit>.d` und Units ohne Verweis auf das
Installationsverzeichnis. Fehlt die Marke oder ist sie beschädigt, löscht er
nichts. Ältere Installationen erhalten Uninstaller und Marke mit dem nächsten
Upgrade durch die aktuelle CLI; von 0.8.8 aus sind das zwei Aufrufe
([Version und Upgrade](#version-und-upgrade)).

MediaMTX (Binary, Unit, `mediamtx.yml`) und Redis bleiben immer erhalten, auch
wenn der Installer sie eingerichtet hat, ebenso alle Redis-Daten einschließlich
der Monitor-Schlüssel. Wer diese entfernen will, löscht sie selbst, etwa für
`node.id: local`:
`redis-cli --scan --pattern 'mediamtx-monitor:node:local:*' | xargs -r redis-cli del`.

Eine erneute Installation nach `--uninstall` ohne `--purge` übernimmt die
vorhandene `collector.yaml` unverändert, einschließlich der Endpoints darin,
und das Dienstkonto. Weil MediaMTX geblieben ist, läuft der Installer dann im
Reuse-Modus ([MediaMTX-Endpoints](#mediamtx-endpoints)).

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

Die Laufzeit benötigt MediaMTX v1.21.0 oder neuer
([MediaMTX-Daten](MEDIAMTX_DATA.md#unterstützte-versionen)).

## Installation

`sudo ./install.sh` wählt automatisch zwischen zwei Wegen:

- **Fresh-Installation:** richtet MediaMTX (standardmäßig v1.22.1, abweichend
  mit `--mediamtx-version VERSION`) zusammen mit Redis, FFmpeg, der Python-venv
  und den Monitor-Diensten ein. Der Installer erkennt die Architektur über
  `/etc/os-release`, `dpkg --print-architecture` und `uname -m`, lädt Binary
  und vollständige `mediamtx.yml` aus demselben offiziellen Release-Archiv und
  prüft dessen SHA-256-Summe. In der `mediamtx.yml` aktiviert er API, RTSP und
  WebRTC und ergänzt ausschließlich die On-Demand-Vorschauregel
  ([Konfigurationsänderungen](#installation-aktualisierung-entfernen)). Ein
  vollständiger Fresh-Lauf ist auf Ubuntu Server 24.04 LTS (amd64) mit
  MediaMTX v1.22.1 und v1.21.0 geprüft.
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
für die Vorschau und ein optionaler Override. Ist der Wert leer, leitet die
Monitor-API die Basis beim Start einmalig ab: Host aus der primären Adresse
des Monitor-Hosts, Port und Verschlüsselung aus dem WebRTC-Listener, den
MediaMTX über `/v3/config/global/get` meldet. Eine Bind-Adresse wie `:8889`,
`0.0.0.0:8889` oder `[::]:8889` liefert dabei nur den Port, nie den
Browser-Host. Die wirksame Basis steht beim Start im Log
(`journalctl -u mediamtx-api`). Ein gesetzter, syntaktisch ungültiger Wert
verhindert den Dienststart; es gibt keinen stillen Rückfall auf die Ableitung.
Ein expliziter Wert ist nötig bei Reverse Proxy, TLS, abweichenden Ports oder
einer entfernten MediaMTX-Instanz.

**Fresh** erzeugt die HTTP-Control-API auf Loopback (Port 9997) und HTTP-WebRTC
auf allen Schnittstellen (Port 8889). `--mediamtx-api-port` und
`--mediamtx-webrtc-port` ändern beide Einstellungen und die
Monitor-Konfiguration gemeinsam. Die Browser-Adresse bildet der Installer aus
der ersten Host-IP; `--mediamtx-webrtc-url` setzt sie ausdrücklich, etwa bei
einem vorhandenen Proxy. TLS-Zertifikate, Proxy oder API-Authentifizierung
richtet der Installer nicht ein.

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
| 8889 | WebRTC und Monitor-Vorschau |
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
Änderungen, ändert es nichts. Ein unbekannter Commit oder lokale Änderungen
eines Dev-Deployments werden einmal durch den geladenen Stand ersetzt. Eine
sehr alte installierte CLI, die nur die Version vergleicht, übernimmt den
Commit-Vergleich nach einem einmaligen Aufruf der aktuellen CLI aus einem
Checkout (`sudo ./mediamtx-monitor --upgrade`).

Ablauf: Das Upgrade baut Programmcode und eine neue venv zunächst neben der
Installation (`…/mediamtx-monitoring-backend.upgrade-*`) und prüft dort
Abhängigkeiten, Python-Syntax und die vorhandene `collector.yaml`. Erst dann
tauscht es Programmcode, venv, `VERSION`, `REVISION` und die drei Monitor-Units
aus und startet nur die Monitor-Dienste neu, die vorher liefen; gestoppte
Dienste und der Autostart bleiben unverändert. Schlägt der Austausch oder ein
Neustart fehl, stellt es den vorherigen Stand und die Dienstzustände wieder
her. Die CLI wird erst nach Erfolg ersetzt. MediaMTX, die `mediamtx.yml`,
das Redis-Paket und die Redis-Daten fasst es nicht an.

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
Adresse, Erreichbarkeit und Version der MediaMTX-API, Adresse und
Erreichbarkeit von Redis sowie das Alter der letzten Stream- und Systemdaten.
Netzwerk-URLs sind nur mögliche Zugänge; ob sie von außen erreichbar sind,
prüft der Befehl nicht. `0.0.0.0` erscheint nie als Browser-Ziel. Nicht
ermittelbare Werte heißen „unbekannt“ beziehungsweise „nicht prüfbar“.

Der Befehl braucht kein sudo, schreibt nichts, startet keine Dienste und
maskiert Zugangsdaten in URLs. Er endet mit 0, wenn alles in Ordnung ist,
sonst mit 1 und konkreten Hinweisen, etwa auf einen inaktiven Dienst, nicht
erreichbare Komponenten oder veraltete Daten (Streams älter als dreimal das
Collector-Intervall, mindestens 10 s; Systemdaten älter als dreimal das
Systemmonitor-Intervall).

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
| `webrtc_base_url` | vom Browser erreichbare Basis der Vorschau | leer oder `http://`/`https://` mit Host, ohne Zugangsdaten, Query und Fragment | leer: beim Start abgeleitet ([MediaMTX-Endpoints](#mediamtx-endpoints)) | setzt der Installer |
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

`redis.namespace` wird getrimmt und auf genau einen abschließenden Doppelpunkt
normalisiert; `node.id` wird getrimmt. Explizit leere oder ungültige Werte
verhindern den Dienststart. Aus beiden entsteht der Prefix aller Redis-Keys,
etwa `mediamtx-monitor:node:node-a:streams:latest` für `node.id: node-a`
([Key-Schema](ARCHITECTURE.md#key-schema)). Redis DB 0 darf mit anderen
Anwendungen geteilt werden, die eigene Namespaces verwenden.

Werte gelten in zwei Ebenen: Standard im Programm, darüber der Wert in der
Datei. Ein Abschnitt, der kein Mapping ist, wird zur Laufzeit stillschweigend
vollständig durch Standards ersetzt; `--check-config` meldet ihn als Fehler.

### Ändern und Wirksamkeit

`install.sh` setzt die beiden Endpoints, alle übrigen Werte kommen aus der
Vorlage. Danach ändert der Betreiber die Datei von Hand; eine Weboberfläche
oder einen Befehl dafür gibt es nicht:

```bash
sudo editor /opt/mediamtx-monitoring-backend/config/collector.yaml
mediamtx-monitor --check-config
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

Ohne lesbare Datei beenden sich Collector und Systemmonitor; die Monitor-API
startet nach einer Warnung mit Standards. Deshalb vor und nach jeder Änderung
prüfen. Zu sichern ist nur die `collector.yaml`; alle übrigen Dateien stellen
Upgrade oder Installer wieder her.

### Konfiguration prüfen

```bash
mediamtx-monitor --check-config                  # installierte Konfiguration
mediamtx-monitor --check-config /pfad/datei.yaml # ausdrücklich gewählte Datei
```

Die Prüfung zeigt jeden wirksamen Wert mit Herkunft (`Datei` oder `Default`)
und den Diensten, die ihn lesen, und benennt Fehler und Warnungen. Sie schreibt
nichts, startet keine Dienste, ändert MediaMTX nicht und braucht kein Netzwerk;
im Repository funktioniert sie auch mit `python3 bin/config_check.py DATEI`.

- **Fehler** (Rückgabecode 1): fehlende oder unlesbare Datei, ungültiges YAML,
  doppelte Schlüssel, Abschnitte, die kein Mapping sind, sowie unzulässige
  Werte (falscher Typ, Port außerhalb 1–65535, Intervalle ≤ 0, unbekannte
  Log-Stufe, ungültige `node.id` oder `webrtc_base_url`).
- **Warnungen** (Rückgabecode 0): unbekannte Schlüssel, die die Dienste
  ignorieren. Fehlende optionale Schlüssel sind kein Fehler.
- Falsche Parameter: Rückgabecode 2.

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
| Redis | `install.sh` installiert bzw. aktualisiert `redis-server` per apt und aktiviert den Dienst; die Redis-Konfiguration bleibt unverändert. `mediamtx-monitor --upgrade` führt kein apt aus |
| `sudo mediamtx-monitor --upgrade` | `collector.yaml` bleibt unverändert; die neue Version prüft sie vorher und bricht ab, wenn sie nicht passt |
| `sudo ./uninstall.sh` | entfernt das Installationsverzeichnis **einschließlich `collector.yaml`**, das Kommando, die Monitor-Units und das Dienstkonto `mediamtxmon`; MediaMTX (Binary, Unit, `mediamtx.yml`) und Redis bleiben |

Vor einer Deinstallation die `collector.yaml` sichern, wenn sie später wieder
gebraucht wird.

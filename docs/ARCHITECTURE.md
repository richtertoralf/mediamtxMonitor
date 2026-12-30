# Architektur

Dieses Dokument beschreibt die vorhandene Architektur des MediaMTX Monitor:
Komponenten, Datenfluss, Datenmodell und die Schnittstellen für andere
Anwendungen. Installation und Betrieb stehen in
[INSTALLATION.md](INSTALLATION.md), die MediaMTX-Felder und ihre Bedeutung in
[MEDIAMTX_DATA.md](MEDIAMTX_DATA.md).

## Zweck und Grenzen

- Der Monitor überwacht genau eine MediaMTX-Instanz, standardmäßig auf
  demselben Host. Er arbeitet strikt lesend: keine Streamsteuerung, kein
  Failover, keine Aufnahme- oder Konfigurationsverwaltung.
- Stream-, Verbindungs- und Transportmetriken stammen ausschließlich aus Daten,
  die MediaMTX über seine Control API bereitstellt, oder aus klar definierten
  Ableitungen dieser Daten. Der Monitor misst nicht selbst gegen Publisher,
  Reader oder Endgeräte und führt keine ICMP-Pings aus. Fehlende
  MediaMTX-Metriken bleiben fehlend; protokollspezifische Unterschiede sind
  beabsichtigt. SRT-`msRTT`, normalisiert als `transport_rtt_ms`, ist eine
  protokollnative Transportmetrik von MediaMTX und kein Netzwerk-Ping.
- Das Systemmonitoring erfasst den Host, auf dem der Monitor läuft, und ist
  von dieser Datenquellengrenze getrennt.
- Der Monitor enthält keine Integrationen für bestimmte andere Anwendungen.
  Andere Anwendungen nutzen die dokumentierten Schnittstellen
  ([HTTP-API](#http-api), [Redis-Vertrag](#redis-vertrag-für-lesende-konsumenten));
  der Monitor kennt sie nicht.

## Komponenten

MediaMTX, Redis, FFmpeg und systemd sind externe Komponenten. Der Monitor
besteht aus drei systemd-Diensten, dem Dashboard und Verwaltungswerkzeugen.

| Komponente | Dateien | Aufgabe |
|---|---|---|
| Collector (`mediamtx-collector.service`) | `bin/mediamtx_collector.py` | serieller Erfassungsloop: Control API lesen, normalisieren, Metriken bilden, nach Redis schreiben |
| Control-API-Client | `bin/mediamtx_client.py` | HTTP-Grenze zur Control API; liefert Rohdaten, keine Interpretation |
| Datenmodell und Normalisierung | `bin/mediamtx_model.py`, `bin/stream_normalizer.py` | unterstützte Versionen und Endpunkte, Zuordnung der Verbindungsdetails, stabiler Snapshot |
| Metriken | `bin/bitrate.py`, `bin/srt_metrics.py`, `bin/rtmp_metrics.py`, `bin/protocol_metrics.py`, `bin/counter_metrics.py`, `bin/connection_history.py`, `bin/connection_lifecycle.py`, `bin/forward_transmission.py` | Bitraten, native Protokollwerte, reset-sichere Intervallzähler, Kurzzeithistorie, Verbindungswechsel, Übertragungsbeleg der Forward-Ziele |
| Redis-Zugriff | `bin/redis_keys.py`, `bin/redis_store.py` | zentrales Key-Schema, Snapshots und Kurzzeithistorie |
| Systemmonitor (`mediamtx-system.service`) | `bin/system_monitor.py` | Host: CPU je Kern mit Steal, I/O-Wait und PSI, Speicher, Datenträger, Netzwerk |
| Monitor-API (`mediamtx-api.service`) | `bin/monitoring_api.py` | FastAPI: `GET /api/streams` und das statische Dashboard |
| Konfiguration | `bin/monitoring_config.py`, `config/collector.yaml` | Defaults und Normalisierung für alle drei Dienste |
| Dashboard | `static/` | Vanilla JavaScript, ruft nur die Monitor-API ab |
| Verwaltung | `mediamtx-monitor`, `bin/monitor_status.py`, `bin/config_check.py` | `--help`, `--version`, `--status`, `--check`, `--upgrade`; `config_check.py` prüft auch beim Start jedes Dienstes |
| Installation | `install.sh`, `uninstall.sh`, `bin/check_reuse_config.py`, `config/monitor-preview-path.yml` | Neuinstallation, Prüfung einer vorhandenen MediaMTX-Installation, Vorschauregel; `uninstall.sh` schreibt und liest die Installationsmarke |
| Diagnose | `cli-tools/` | eigenständige Skripte (`curl`, `jq`) direkt gegen die Control API, unabhängig vom Monitor-Stack |

## Datenfluss

```text
MediaMTX Control API
  → mediamtx_client          (Rohdaten)
  → Normalisierung           (stabiles Monitoring-Modell)
  → Metriken                 (Bitrate, RTT, Protokollwerte, Intervallzähler)
  → Redis                    (Snapshot, Messzustand, Kurzzeithistorie ca. 60 s)
  → FastAPI /api/streams
  → Dashboard im Browser     (HTTP-Polling, keine WebSockets)

Host → system_monitor → Redis → FastAPI → Dashboard
```

Die Daten durchlaufen getrennte Ebenen: Rohdaten der Control API (Feldnamen der
jeweiligen MediaMTX-Version), das normalisierte Modell, gemessene oder
berechnete Metriken, gegebenenfalls eine nachvollziehbare Bewertung mit Gründen
und schließlich die Darstellung. Messwerte sind noch keine Bewertung.

## Fachliche Objekte

- **Stream:** ein MediaMTX-Pfad. MediaMTX meldet auch konfigurierte, inaktive
  Pfade; ein Stream gilt erst als laufend, wenn MediaMTX ihn mit `available`
  und `online` meldet. Collector und API liefern alle Pfade; welche Streams das
  Dashboard zeigt und welches Statusabzeichen sie tragen, entscheidet die
  Darstellung.
- **Publisher:** die Quelle eines Streams, mit eigener Verbindungsidentität,
  Richtung, Verkehrsdaten und gegebenenfalls protokollspezifischen
  Transportmetriken.
- **Reader:** konsumiert einen Stream. Reader und Publisher teilen
  Hilfsstrukturen, bleiben aber getrennte Konzepte; Richtung, Metriken,
  Zustands-Keys und Bewertung lassen ihre Rolle erkennen.
- **Forward-Ziel:** ein Ausgang, den MediaMTX selbst aufbaut. Es ist kein
  Reader: keine Client-Verbindung, keine Reader-Metriken, nur die von MediaMTX
  gemeldeten Beobachtungswerte. Reader und Forward-Ziele erscheinen gemeinsam
  unter OUT. Ziel-URLs, Stream-Keys und Zugangsdaten werden nie übernommen.
- **Node:** die überwachte MediaMTX-Instanz. `node.id` aus der Konfiguration
  ist Teil aller Redis-Keys; die Laufzeit überwacht einen Node.

## Erfassung

MediaMTX ist die einzige Quelle für die aktuell existierenden Publisher und
Reader. Der Collector liest die Pfadliste etwa einmal pro Sekunde
(`collector.interval_seconds`) und fragt in diesem schnellen Pfad nur die
Detaillisten der dort tatsächlich referenzierten Verbindungstypen ab. Die
Reader stehen in der Pfadliste; nur wenn das Array fehlt oder kürzer als
`readerCount` ist (ab MediaMTX v1.22), liest er die Reader-Liste des Pfades
nach. Nach
jeder erfolgreichen Pfadabfrage ersetzt er den aktuellen Snapshot vollständig.
Eine fehlgeschlagene Abfrage überschreibt nichts; der letzte Stand altert.

Ebenfalls in jedem Zyklus liest er `/v3/info`. Version und Startzeit von
MediaMTX speichert er als eigene Werte, damit die API sie auch bei leerer
Streamliste liefert und ein MediaMTX-Neustart sofort erkennbar ist.

Forward-Ziele, statische Quellen und die optionale JSON-Diagnosedatei
aktualisiert der Collector seltener, standardmäßig alle 5 Sekunden. Pfade mit
`forwardDestCount` 0 fragt er dabei nicht ab.
Forward-Ziele tragen ihre eigene Messzeit, die ein späterer Snapshot nicht
verjüngt.

MediaMTX-Connection-IDs sind eigenständige aktuelle Verbindungen. Der Monitor
dedupliziert reconnectende Reader nicht über IP, Port oder Zeitfenster;
mehrere gleichzeitig gemeldete Verbindungen erscheinen gleichzeitig.
Kurzzeithistorien sind vom aktuellen Zustand getrennt: Sie dürfen nach einem
Disconnect bis zu ihrer TTL bestehen, werden aber weder zur Erkennung von
Verbindungen noch zum Zusammenführen von Snapshots verwendet.

## Redis

### Snapshot, Messzustand und Kurzzeithistorie

Redis hält den aktuellen JSON-Snapshot ohne Ablaufzeit sowie kurzlebigen
Messzustand für Delta- und Glättungsberechnungen; beide Rollen sind in API und
Key-Namen unterscheidbar. Je Verbindung führt der Monitor eine zeitlich
begrenzte Kurzzeithistorie als Sorted Set: Score ist der reale Messzeitpunkt,
alte Samples werden zeitbasiert entfernt, verwaiste Historien laufen per TTL
aus. Sie ist kein Langzeitarchiv. Die 10-s- und 60-s-Fenster entstehen aus
dieser einen Historie.

Für die SRT-Transport-RTT bildet die Auswertung p50 und p95 linear
interpoliert; die Variation ist `p95 - p50`. Vom Collector aus nativen
SRT-Gesamtzählern gebildete Intervallereignisse werden innerhalb der Fenster
summiert.

### Key-Schema

Redis-Keys entstehen ausschließlich über die Builder in `bin/redis_keys.py`.
Erst an der zentralen Redis-I/O-Grenze erhalten sie den Prefix
`<redis.namespace>node:<node.id>:`, standardmäßig `mediamtx-monitor:node:local:`.
Die folgenden Keys sind ohne diesen Prefix angegeben. Redis DB 0 kann mit
anderen Anwendungen geteilt werden, solange diese eigene Namespaces verwenden.

- Nicht-SRT-Verbindungen halten kumulative MediaMTX-Zähler unter
  `{pub|rd}:<path>:<type>:<connection-id>:counters:<native-field>`,
  Pfadzähler unter `path:<path>:<source-identity>:<native-field>`,
  HLS-Muxer-Zähler unter `hls-muxer:<path>:<created>:<native-field>`. Source-ID
  bzw. Muxer-Erstellzeit verhindern, dass Historie auf eine neue Generation
  übergeht. Alle laufen mit der TTL des Messzustands aus.
- Intervallwerte stehen in der Kurzzeithistorie unter `history:<identity>`.
- Die SRT-Health-Keys bilden einen eigenen Zweig mit eigener Semantik.

Der normalisierte Nicht-SRT-Vertrag trennt `common` (Richtung, Protokoll,
Adresse, Erstellzeit, Zustand, Bytes und Rate, soweit vorhanden) von
`protocol_metrics` (native Gauges, Metadaten und reset-sichere
Intervallzähler). `window_metrics.protocol_counters` enthält die aus der
Historie summierten Ereignisse. Jitter bleibt ein Gauge mit kurzer
`jitter_history` und wird nie als Zähler behandelt. HLS-Sessions erhalten aus
ihrer Verbindungshistorie einen arithmetischen 10-s-Mittelwert über mindestens
zwei `tx_mbps`-Samples; Pollwert und native Byte-Zähler bleiben im Snapshot
unverändert, zusätzliche Keys entstehen nicht. Pfadfehler stehen unter
`path_metrics` (`scope: path`), HLS-Muxerdaten getrennt unter `hls_muxer`
(`scope: hls_muxer`); beide werden keiner einzelnen Verbindung zugeschrieben.

### Redis-Vertrag für lesende Konsumenten

Andere Anwendungen dürfen den Stream-Snapshot und den Systemstand lesend aus
Redis übernehmen, statt MediaMTX oder den Rechner selbst abzufragen. Der
Monitor kennt diese Anwendungen nicht. Vertragsversion 1 (Keys ohne
[Prefix](#key-schema)):

| Key | Inhalt |
|---|---|
| `streams:latest` | Liste der normalisierten [Pfade](#pfade) |
| `streams:latest:meta` | [Vertrag, Generation und Messzeiten](#meta-wert) dieses Stands |
| `streams:latest:collected_at` | Schreibzeitpunkt (älterer Einzelwert) |
| `streams:latest:preview_paths` | Zahl aktiver Vorschaupfade |
| `system:latest` | [Systemstand](#systemstand) des Rechners, auf dem der Monitor läuft |

Alle Werte sind JSON ohne Ablaufzeit in Redis. Der Collector schreibt die vier
Werte unter `streams:latest` in einer Redis-Transaktion. Wer `streams:latest`
und `streams:latest:meta` mit einem `MGET` liest, erhält einen kohärenten
Stand. Der Systemmonitor schreibt `system:latest` unabhängig davon in eigenem
Takt.

Zugesagt sind die in diesem Abschnitt genannten Felder mit Namen, Typ, Einheit
und Bedeutung. Weitere Felder der Snapshots, etwa die Rohwerte unter `details`,
gehören nicht zum Vertrag; wer eines braucht, schlägt es als Issue vor. Der
Vertrag wächst nur um zusätzliche Felder und Keys, Konsumenten übergehen
unbekannte. Eine inkompatible Änderung erhöht `contract_version`; die Version
gilt für alle Keys des Vertrags. `tests/test_redis_contract.py` sichert ihn ab.

#### Gültigkeit und fehlende Daten

Zeiten sind Unix-Sekunden nach der Uhr des Monitor-Rechners. Jeder Stand nennt
in `valid_until`, bis wann er gilt: Messzeit plus drei Erfassungsintervalle, in
der Vorgabe 3 s für Pfade und Verbindungsdetails, 15 s für Forward-Ziele und
30 s für den Systemstand. Die Intervalle sind einstellbar; maßgeblich ist
deshalb `valid_until`, keine feste Frist. Eine fehlgeschlagene Erfassung
überschreibt nichts; der alte Stand läuft ab.

| Lage | Bedeutung |
|---|---|
| Key fehlt oder ist nicht lesbar | unbekannt: noch nichts erfasst oder Redis geleert |
| andere `contract_version` als erwartet | nicht auswerten |
| `valid_until` überschritten | veraltet: Collector oder Systemmonitor, Redis-Schreiben oder MediaMTX liefern nicht; die Werte sind der letzte bekannte Stand, kein aktueller |
| Feld fehlt oder ist `null` | kein Messwert: unbekannt, nie `0` oder `false` |
| Pfad fehlt in einer gültigen Liste | MediaMTX führt diesen Pfad nicht; ausgenommen sind Vorschaupfade und alles unter `collector.ignore_path_prefixes`, sie stehen nie in der Liste |

#### Meta-Wert

`streams:latest:meta`:

| Feld | Bedeutung |
|---|---|
| `contract_version` | `1`; steigt bei einer inkompatiblen Änderung |
| `node_id` | `node.id` aus der Konfiguration |
| `generation` | neu bei jedem Collector-Start und jeder Neukonfiguration; der Übertragungsbeleg der Forward-Ziele beginnt dann neu, Raten und Zeitfenster einer weiter bestehenden Verbindung laufen weiter |
| `sequence` | steigt mit jedem geschriebenen Stand einer Generation; Lücken möglich |
| `collected_at` | Schreibzeitpunkt, gleich `streams:latest:collected_at` |
| `valid_until` | Messzeit der Pfadliste plus drei Collector-Intervalle |
| `mediamtx` | `version` und `started` aus `/v3/info` |
| `sections.paths` | `status`, `measured_at`, `valid_until` der Pfadliste |
| `sections.details` | dasselbe für Verbindungsdetails und HLS-Muxer; `incomplete` mit den Endpunkten unter `failed`, wenn eine Abfrage fehlschlug. Dann können Werte unter `source` fehlen, obwohl der Sender liefert |
| `sections.forwards` | letzte Abfrage der Forward-Ziele, gültig drei Abfrageintervalle; `incomplete`, wenn ein Pfad fehlschlug oder noch nicht abgefragt ist |

#### Pfade

`streams:latest` ist eine Liste mit einem Objekt je Pfad. Ein Punkt im
Feldnamen steht für ein verschachteltes Objekt.

| Feld | Typ, Einheit | Bedeutung | Ohne Wert |
|---|---|---|---|
| `name` | Text | Pfadname in MediaMTX, eindeutig in der Liste | immer vorhanden |
| `available` | Wahrheitswert | der Pfad lässt sich lesen; mit `alwaysAvailable` in MediaMTX auch ohne Sender | fehlt, wenn MediaMTX es nicht meldet |
| `online` | Wahrheitswert | der Pfad hat einen Sender oder eine konfigurierte Quelle, auch eine nicht erreichbare | wie `available` |
| `onlineTime` | Text, RFC 3339 | seit wann der Sender liefert | fehlt, solange der Pfad nicht `online` ist |
| `recording` | Wahrheitswert | in MediaMTX ist ein Recorder für den Pfad aktiv; kein Nachweis geschriebener Dateien | fehlt vor MediaMTX v1.22 |
| `inboundBytes` | ganze Zahl, Byte | seit Beginn des Streams empfangen; ein neuer Stream beginnt bei 0. Mit `alwaysAvailable` zählt das Ersatzsignal mit, und der Zähler läuft über einen Senderwechsel weiter | immer vorhanden, ohne Stream `0` |
| `source.type` | Text | Verbindungstyp nach MediaMTX, etwa `srtConn`, `rtmpConn`, `rtspSession`, `webRTCSession` oder `srtSource` | `null`: weder Sender noch konfigurierte Quelle |
| `source.bitrate_mbps` | Zahl, Mbit/s | Eingangsrate; bei SRT der Wert von MediaMTX, sonst aus dem Bytezähler berechnet und über etwa 5 s geglättet | `null` bei der ersten Messung und nach einem Zählerrücksprung |
| `source.transport_rtt_ms` | Zahl, ms | Transport-RTT der SRT-Verbindung | fehlt außer bei SRT |
| `source.srt_health.rtt_ms` | Zahl, ms | derselbe Wert; `source.transport_rtt_ms` hat Vorrang | fehlt außer bei SRT und bei RTT 0 |
| `source.srt_latency_ms` | Zahl, ms | für die Verbindung ausgehandelte SRT-Latenz (TSBPD), keine gemessene Verzögerung | fehlt außer bei SRT |
| `source.window_metrics.events.10s`, `source.window_metrics.events.60s` | Objekt | [SRT-Ereignisse](#srt-ereignisse) der letzten 10 und 60 s | fehlt außer bei SRT und bis zur zweiten Messung einer Verbindung |
| `forward_observation`, `forwardDestinations` | Objekt, Liste | [Forward-Ziele](#forward-ziele) und Stand ihrer Abfrage | immer vorhanden |

Ein Sender liefert, wenn `available` und `online` beide `true` sind. Eines
allein genügt nicht: Für eine konfigurierte Quelle ohne Verbindung (Typen auf
`Source`) meldet MediaMTX `online` `true` und `available` `false`, mit
`alwaysAvailable` ohne Sender umgekehrt. Nur solange beide `true` sind, gelten
`onlineTime` und die Werte unter `source`. Sonst sind sie kein Messwert eines
Senders: `onlineTime` kann die Nullzeit `0001-01-01T00:00:00Z` sein,
`source.bitrate_mbps` `null`, `0` oder die Rate des Ersatzsignals.

#### SRT-Ereignisse

Je Fenster stehen die Zunahmen der SRT-Zähler von MediaMTX als Zahl der Pakete.
`0` ist gemessen: im Fenster kam nichts hinzu.

| Zähler | Pakete, die der Empfänger |
|---|---|
| `drop_packets` | verworfen und nicht an MediaMTX weitergegeben hat |
| `belated_packets` | zu spät erhalten und deshalb ignoriert hat |
| `undecrypt_packets` | nicht entschlüsseln konnte |
| `loss_packets` | als fehlend erkannt hat, verloren oder in falscher Reihenfolge |
| `retrans_packets` | als Wiederholung erhalten hat |

Eine neue Verbindung beginnt ohne Fenster. Eine Stufe steht nicht im Snapshot.
Wer Latenzreserve oder Ereignisse in Stufen einteilt, verwendet die Regeln
unter [SRT-Bewertung](MEDIAMTX_DATA.md#srt-bewertung), damit Monitor und
Konsument dieselbe Stufe nennen. Was ein Konsument davon anzeigt, entscheidet
er selbst.

#### Forward-Ziele

Je Pfad steht `forward_observation`:

| `status` | Bedeutung |
|---|---|
| `ok` | Liste mit `measured_at` und `valid_until` erfolgreich abgefragt; leer heißt: keine Forward-Ziele |
| `error` | Abfrage fehlgeschlagen; Liste leer, Inhalt unbekannt |
| `pending` | Pfad nach der letzten Abfrage aufgetaucht; Inhalt unbekannt |

`forwardDestinations` enthält je Ziel, nie mit Adresse oder Zugangsdaten:

| Feld | Bedeutung |
|---|---|
| `id` | native Kennung in MediaMTX; bleibt, solange das Ziel unverändert konfiguriert ist (ab MediaMTX v1.21.3) |
| `type` | Protokoll nach MediaMTX, etwa `srt` oder `rtmp` |
| `state` | Zustand nach MediaMTX: `idle`, `forwarding` oder `error` |
| `transmission` | bewerteter Übertragungsbeleg |

`transmission`:

| Feld | Bedeutung |
|---|---|
| `status` | `sending`: Zustand `forwarding` und `outboundBytes` seit der vorigen erfolgreichen Abfrage gewachsen, Abstand höchstens drei Abfrageintervalle; `not_sending`: Zustand `idle` oder `error`, oder kein Wachstum; `unknown`: kein Beleg |
| `reason` | `bytes_growing`, `state_idle`, `state_error`, `no_byte_growth`, `first_sample`, `sample_gap`, `counter_reset`, `no_byte_counter` oder `state_unknown` |
| `since` | erste Abfrage der laufenden Übertragung, sonst `null` |
| `since_observed` | `true`: Beginn beobachtet; `false`: lief schon bei der ersten Beobachtung, der echte Beginn ist früher und unbekannt |
| `last_growth_at` | letzte Abfrage mit Wachstum |
| `ended_at` | erste Abfrage ohne Übertragung nach dem letzten Wachstum; `null`, solange übertragen wird |

Der Beleg sagt nur, dass MediaMTX Daten an das Ziel sendet, nicht, dass eine
Plattform sie annimmt oder veröffentlicht. Fehlt ein Forward-Ziel in einer
Liste mit `status: ok`, existiert es nicht mehr; sein Ende liegt zwischen der
vorigen und dieser Abfrage. Der Bewertungszustand liegt im Speicher des
Collectors (`bin/forward_transmission.py`) und beginnt mit jeder Generation
neu.

#### Systemstand

`system:latest` beschreibt den Rechner des Monitors, nicht einen entfernten
MediaMTX-Rechner. Der erste Stand entsteht ein Erfassungsintervall nach dem
Start des Systemmonitors.

| Feld | Typ, Einheit | Bedeutung |
|---|---|---|
| `timestamp` | Unix-Sekunden | Messzeit |
| `valid_until` | Unix-Sekunden | `timestamp` plus drei `system_monitor.interval_seconds`; fehlt bis Monitor v0.9.5, der Stand gilt dann als unbekannt |
| `cpu.logical_cores` | ganze Zahl | logische Kerne |
| `cpu.busy_percent` | Zahl, % aller Kerne | belegte Zeit seit der vorigen Erfassung: alles außer Idle und I/O-Wait, Steal eingeschlossen |
| `cpu.steal_percent` | Zahl, % aller Kerne | Zeit, die der Host der VM nicht gab; `0` auch auf Systemen, die sie nicht melden |
| `cpu.iowait_percent` | Zahl, % aller Kerne | Warten auf Ein-/Ausgabe, nicht in `cpu.busy_percent` enthalten |
| `cpu.hints` | Liste | zutreffende [CPU-Hinweise](TROUBLESHOOTING.md#cpu-anzeige-und-hinweise): `saturation`, `steal`, `pressure`; leer heißt: keiner |
| `memory.total`, `memory.available` | ganze Zahl, Byte | Arbeitsspeicher gesamt und ohne Auslagern verfügbar |
| `memory.percent` | Zahl, % | nicht verfügbarer Anteil von `memory.total` |
| `net_mbit_rx`, `net_mbit_tx` | Zahl, Mbit/s | Empfang und Versand seit der vorigen Erfassung; `null` beim ersten Stand nach dem Start und wenn die Zählersumme sinkt, etwa weil eine Schnittstelle wegfällt |

Die Netzrate summiert alle Schnittstellen außer Loopback, Docker, Bridges,
`veth` und `tun`. Verkehr durch ein VPN mit anderem Schnittstellennamen, etwa
WireGuard `wg0`, zählt deshalb zusätzlich zur Schnittstelle, die ihn trägt.

Eine Bewertung gibt es nur für die CPU (`cpu.hints`, Erklärungen, keine
Alarme). Für Speicher und Netz legt der Monitor keine Schwellen fest;
Konsumenten zeigen diese Werte ohne Wertung.

## HTTP-API

`GET /api/streams` liefert den aktuellen Stand für das Dashboard und für
andere lesende Anwendungen:

| Feld | Bedeutung |
|---|---|
| `streams` | normalisierter Stream-Snapshot (wie `streams:latest`); leer, wenn kein lesbarer Snapshot vorliegt |
| `collected_at` | Unix-Zeitpunkt des letzten erfolgreichen Collector-Snapshots oder `null` |
| `webrtc_base_url` | Basis der Vorschau: der eingestellte Wert, sonst aus dem WebRTC-Listener von MediaMTX mit der primären Adresse des Monitor-Hosts gebildet; leer, solange keine bekannt ist ([MediaMTX-Endpoints](INSTALLATION.md#mediamtx-endpoints)) |
| `webrtc_base_url_configured` | `true`: eingestellter Wert, gilt unverändert; `false`: gebildeter Wert, ein Browser ersetzt den Host durch den, über den er die Monitor-API erreicht |
| `snapshot_refresh_ms` | konfiguriertes Aktualisierungsintervall für Snapshot-Daten |
| `streamlist_refresh_ms` | konfiguriertes Pollingintervall der Streamliste im Browser |
| `inactive_card_timeout_seconds` | konfigurierte Zeit in Sekunden, nach der das Dashboard die Karte eines nicht mehr laufenden Streams ausblendet; `0` = nie |
| `monitor_version` | installierte Monitor-Version aus `VERSION` |
| `mediamtx_version` | in jedem Collector-Zyklus über `/v3/info` beobachtete MediaMTX-Version, unabhängig von der Streamliste; ohne Beobachtung `null` |
| `mediamtx_started` | über `/v3/info` beobachteter Startzeitpunkt; ändert sich bei einem MediaMTX-Neustart |
| `preview_path_count` | Zahl aktiver `__preview__`-Pfade |
| `systeminfo` | aktueller System-Snapshot (wie `system:latest`); leeres Objekt, wenn keiner lesbar ist |

Die API liest nur über den zentralen Store, fragt die Control API nicht für
Streamdaten ab und normalisiert nicht erneut. An das Frontend gibt sie die
WebRTC-Adresse der Vorschau weiter, nicht die Adresse der Control API. Sie hat
keine schreibenden Routen und keine Anmeldung
([Sicherheit](INSTALLATION.md#geheimnisse-und-berechtigungen)).

## Dashboard

Das Dashboard ist Vanilla JavaScript ohne Build-Schritt. Es ruft
ausschließlich die Monitor-API ab und setzt externe Werte nur escaped in das
DOM. Neben normalisierten Feldern wertet es für einzelne Protokolle noch native
Werte aus `details` aus, berechnet die Beziehung zwischen SRT-RTT und
TSBPD-Latenz und klassifiziert SRT-Ereignisfenster als `OK`, `WARN`, `CRIT`
oder `RECENT`; Renderer-Tests sichern diesen Stand ab. Neue, wiederverwendbare
Metriksemantik gehört ins Backend. Das LIVE-Kennzeichen einer Weiterleitung
folgt allein dem Übertragungsbeleg `transmission.status` `sending`, den auch
Redis-Konsumenten lesen.

Unter dem Kopfband steht die Leiste „Was sendet“, sobald ein Pfad Forward-Ziele
hat; sie bleibt bis zum Neuladen in Höhe und Lage gleich. Sie nennt je Pfad mit
sendender Weiterleitung den Pfad und die Typen der Ziele (`LIVE · srtcam → SRT,
RTMP`), nie deren Adresse. Was nicht in eine Zeile passt, zählt „… +N“. Ohne
sendende Weiterleitung steht dort „Keine Weiterleitung sendet“.

Das Dashboard fragt die API erst nach Abschluss des vorigen Abrufs erneut ab;
ein Abruf gilt nach 5 s als gescheitert. Ein Abruffehler ersetzt die Anzeige
nie durch eine leere Liste. Es unterscheidet drei Zustände, die alle den
letzten Stand sichtbar lassen:

- **Stream weg:** Ein Stream, für den eine Karte besteht, läuft nicht mehr. Die
  Karte bleibt mit „KEIN STREAM seit“ und der Erfassungszeit des ersten
  Snapshots ohne den Stream stehen und zeigt die aktuellen Daten des Pfades
  (oder keine, wenn MediaMTX ihn nicht mehr listet). Eine angehakte Vorschau
  zeigt ein Pausezeichen und startet bei Rückkehr des Streams von selbst. Die
  Karte bleibt, bis der Stream zurückkehrt, der Betrachter sie ausblendet, die
  Seite neu geladen wird oder `frontend.inactive_card_timeout_seconds` abläuft
  (Standard 360 s, `0` = unbegrenzt;
  [Konfiguration](INSTALLATION.md#konfiguration)). Diese Zeit beginnt mit dem
  ersten nicht veralteten Snapshot ohne den Stream und wird an `collected_at`
  gemessen, nicht an der Uhr des Browsers. Ausgeblendet wird nur, wenn ein
  nicht veralteter Snapshot den Stream weiterhin nicht zeigt; veraltete
  Serverdaten und eine unterbrochene Verbindung lassen die Karte stehen. Kehrt
  der Stream zurück, beginnt die Zeit beim nächsten Verlust neu, und eine
  ausgeblendete Karte erscheint sofort wieder. Das Ausblenden betrifft nur die
  Anzeige im Browser, nicht MediaMTX-Pfade oder Redis-Daten.
- **Serverdaten veraltet:** `collected_at` ist älter als 10 s oder fehlt.
- **Browser ohne Verbindung:** Der Abruf der Monitor-API scheitert; das
  Kopfband meldet die Unterbrechung.

In den beiden letzten Fällen sind die Karten gedämpft und zeigen kein LIVE;
die Leiste „Was sendet“ zeigt „Kein aktueller Nachweis“.
Zusätzlich steht unter dem Kopfband ein Störungsblock mit Grund, Zeitpunkt,
angezeigtem Stand und Handlung, ohne Verbindung rot, bei veralteten
Serverdaten bernstein. Er verschwindet erst mit frischen Daten.

Farben, Schriftgrößen und Abstände kommen aus `static/css/ui-tokens.css`. Der
Knopf rechts im Kopfband schaltet zwischen dunkler (Standard) und heller
Darstellung um und nennt den Zielmodus; die Wahl gilt je Browser
(`localStorage`), einen Serverzustand gibt es dafür nicht.
`static/js/mode-init.js` wendet sie vor dem ersten Zeichnen an. Zustände stehen
in beiden Modi als Wort, Farbe ist nie der einzige Bedeutungsträger: Grün
markiert nur Statuspunkte, Bernstein eine Warnung bei laufendem Betrieb, Rot
einen Ausfall (etwa „KEIN STREAM“) oder einen Fehler.

## Vorschau

Die Vorschau ist ein eigener Weg aus Dashboard, MediaMTX und FFmpeg. Sie
startet nur, wenn auf einer Streamkarte „Vorschau anzeigen“ angehakt ist. Der
Browser öffnet dann `<Basis>/__preview__/<pfad>`; die Basis ist
`webrtc_base_url` oder, ohne eingestellten Wert, der Host des Dashboards
(`static/js/preview.js`). Daneben fragt er einmal die Wiedergabeseite ab, was
keinen Transcoder startet: Antwortet sie nicht, zeigt die Karte Ursache und
Abhilfe statt des Rahmens und prüft alle 15 Sekunden erneut. Fehler nach dem
Laden der Seite meldet MediaMTX selbst im Rahmen. MediaMTX startet
über die Vorschauregel (`config/monitor-preview-path.yml`, `runOnDemand`)
einen FFmpeg-Transcoder, den sich alle Betrachter eines Pfades teilen, und
beendet ihn nach `runOnDemandCloseAfter`, wenn kein Leser mehr übrig ist. Der
Monitor verwaltet keine Transcoder.

Die Vorschau ist mit niedriger Auflösung und Bitrate auf geringe Bandbreite
beim Betrachter ausgelegt und kostet dafür je Pfad Server-CPU für Dekodierung
und Neukodierung.

## Regeln für Änderungen

1. Dienste greifen über `bin/mediamtx_client.py` auf die Control API zu.
   Installer- und Verwaltungshilfen (`bin/check_reuse_config.py`,
   `bin/monitor_status.py`) und `cli-tools/` dürfen sie direkt abfragen.
2. Entry Points laden Konfiguration, richten Logging ein und verdrahten
   Komponenten; sie enthalten keine umfangreiche Fachlogik. Ein Modulimport
   öffnet keine Verbindung und startet keinen Loop.
3. Rohdaten werden vor der Ausgabe in das stabile Modell normalisiert;
   protokollspezifische Interpretation bleibt von allgemeinen Streamdaten
   getrennt, Bewertung von Erfassung und Berechnung.
4. Redis-Keys entstehen nur über `bin/redis_keys.py`.
5. MediaMTX allein bestimmt den aktuellen Verbindungsbestand; Historie erzeugt
   oder verlängert keinen aktuellen Zustand. Reconnectende Reader werden nicht
   über Adresse, Port oder Zeitfenster dedupliziert.
6. HTTP-API und Redis-Vertrag ändern sich nur kompatibel.
7. Zugangsdaten, Stream-Keys und Ziel-URLs erreichen weder Redis noch API noch
   Logs.
8. Installation und Deployment bleiben von der Monitoring-Logik getrennt.

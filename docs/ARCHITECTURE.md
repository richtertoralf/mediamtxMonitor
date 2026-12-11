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

Andere Anwendungen dürfen den Stream-Snapshot lesend aus Redis übernehmen,
statt MediaMTX selbst abzufragen. Der Monitor kennt diese Anwendungen nicht.
Vertragsversion 1 (Keys ohne Prefix):

| Key | Inhalt |
|---|---|
| `streams:latest` | Liste der normalisierten Pfade |
| `streams:latest:meta` | Vertrag, Generation und Messzeiten dieses Stands |
| `streams:latest:collected_at` | Schreibzeitpunkt (älterer Einzelwert) |
| `streams:latest:preview_paths` | Zahl aktiver Vorschaupfade |

Der Collector schreibt die vier Werte in einer Redis-Transaktion. Wer
`streams:latest` und `streams:latest:meta` mit einem `MGET` liest, erhält einen
kohärenten Stand.

`streams:latest:meta`:

| Feld | Bedeutung |
|---|---|
| `contract_version` | `1`; steigt bei einer inkompatiblen Änderung |
| `node_id` | `node.id` aus der Konfiguration |
| `generation` | neu bei jedem Collector-Start und jeder Neukonfiguration; kein Messzustand überdauert sie |
| `sequence` | steigt mit jedem geschriebenen Stand einer Generation; Lücken möglich |
| `collected_at` | Schreibzeitpunkt, gleich `streams:latest:collected_at` |
| `valid_until` | Messzeit der Pfadliste plus drei Collector-Intervalle |
| `mediamtx` | `version` und `started` aus `/v3/info` |
| `sections.paths` | `status`, `measured_at`, `valid_until` der Pfadliste |
| `sections.details` | dasselbe für Verbindungsdetails und HLS-Muxer; `incomplete` mit den Endpunkten unter `failed`, wenn eine Abfrage fehlschlug |
| `sections.forwards` | letzte Abfrage der Forward-Ziele, gültig drei Abfrageintervalle; `incomplete`, wenn ein Pfad fehlschlug oder noch nicht abgefragt ist |

Zeiten sind Unix-Sekunden. Nach `valid_until` gilt ein Stand als veraltet:
Collector, Redis-Schreiben oder MediaMTX liefern nicht. Eine fehlgeschlagene
Pfadabfrage überschreibt nichts; der alte Stand läuft ab.

Je Pfad steht `forward_observation`:

| `status` | Bedeutung |
|---|---|
| `ok` | Liste mit `measured_at` und `valid_until` erfolgreich abgefragt; leer heißt: keine Forward-Ziele |
| `error` | Abfrage fehlgeschlagen; Liste leer, Inhalt unbekannt |
| `pending` | Pfad nach der letzten Abfrage aufgetaucht; Inhalt unbekannt |

Je Forward-Ziel steht `transmission`, der bewertete Übertragungsbeleg:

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

Der Vertrag wächst nur um zusätzliche Felder. Eine inkompatible Änderung
erhöht `contract_version`. `tests/test_redis_contract.py` sichert ihn ab.

## HTTP-API

`GET /api/streams` liefert den aktuellen Stand für das Dashboard und für
andere lesende Anwendungen:

| Feld | Bedeutung |
|---|---|
| `streams` | normalisierter Stream-Snapshot (wie `streams:latest`); leer, wenn kein lesbarer Snapshot vorliegt |
| `collected_at` | Unix-Zeitpunkt des letzten erfolgreichen Collector-Snapshots oder `null` |
| `webrtc_base_url` | wirksame, vom Browser erreichbare Basis der Vorschau oder `null` ([MediaMTX-Endpoints](INSTALLATION.md#mediamtx-endpoints)) |
| `snapshot_refresh_ms` | konfiguriertes Aktualisierungsintervall für Snapshot-Daten |
| `streamlist_refresh_ms` | konfiguriertes Pollingintervall der Streamliste im Browser |
| `inactive_card_timeout_seconds` | konfigurierte Zeit in Sekunden, nach der das Dashboard die Karte eines nicht mehr laufenden Streams ausblendet; `0` = nie |
| `monitor_version` | installierte Monitor-Version aus `VERSION` |
| `mediamtx_version` | in jedem Collector-Zyklus über `/v3/info` beobachtete MediaMTX-Version, unabhängig von der Streamliste; ohne Beobachtung `null` |
| `mediamtx_started` | über `/v3/info` beobachteter Startzeitpunkt; ändert sich bei einem MediaMTX-Neustart |
| `preview_path_count` | Zahl aktiver `__preview__`-Pfade |
| `systeminfo` | aktueller System-Snapshot; leeres Objekt, wenn keiner lesbar ist |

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
Browser öffnet dann `<webrtc_base_url>/__preview__/<pfad>`; MediaMTX startet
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

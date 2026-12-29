# MediaMTX-Daten

Welche MediaMTX-Versionen der Monitor unterstützt, welche Daten er aus der
Control API liest und wie er sie je Protokoll auswertet und darstellt.

## Unterstützte Versionen

Der Monitor unterstützt MediaMTX ab v1.21.0; Neuinstallationen erhalten
v1.23.0. Grundlage ist die offizielle
[Control-API-Definition für v1.23.0](https://github.com/bluenviron/mediamtx/blob/v1.23.0/api/openapi.yaml).
Alle gelesenen Felder existieren seit v1.21.0, außer den unten genannten aus
v1.21.3 und v1.22.0; fehlen sie, entfallen ihre Anzeigen oder der Monitor
verfährt wie bei v1.21. Praktisch geprüft sind v1.21.0, v1.22.1 und v1.23.0
(v1.23.0 nach einem Upgrade von v1.22.1).

Der Collector fragt `/v3/info` in jedem Erfassungszyklus ab. `version` und
`started` sind die einzige Quelle für die Servermetadaten und werden
unabhängig von vorhandenen Streams gespeichert. Bei einer älteren oder
unlesbaren Version übernimmt er keine Streamdaten.

Neue MediaMTX-Versionen werden auf neue Felder, veraltete Felder und
Diagnosemöglichkeiten geprüft; Anpassungen laufen über
[Issues](https://github.com/richtertoralf/mediamtxMonitor/issues). Welche
Daten der Monitor grundsätzlich verwendet, regelt
[ARCHITECTURE.md](ARCHITECTURE.md#zweck-und-grenzen): nur MediaMTX-Daten und
klar definierte Ableitungen.

### Versionsabhängigkeiten

Änderungen in MediaMTX v1.23.0 und ihr Umgang im Monitor:

| Änderung | Umgang im Monitor |
|---|---|
| SRT: Überlauf des Zeitzählers einer Verbindung hält Streams nicht mehr an (Fehler in v1.21.4 bis v1.22.1) | Grund für v1.23.0 bei Neuinstallationen; [Fehlersuche](TROUBLESHOOTING.md#srt-stream-steht-etwa-alle-72-minuten) |
| Zugangsdaten in `conf` der Forward-Ziele und in RTMP-URLs werden in API-Antworten verborgen | kein Einfluss: `conf` und URLs liest der Monitor nicht, Identität eines Ziels bleibt die native `id` |
| `includeRecordings` für `/v3/paths/list`: zusätzlich Pfade, die nur Aufnahmen haben | nicht genutzt; ohne den Parameter bleibt die Liste wie bisher |
| eingebettete Web-Oberfläche (`ui`, in der Vorgabe aus, `uiAddress` `:8050`) mit eigener Berechtigung `ui` | nicht genutzt; die Fresh-Installation schaltet sie nicht ein |
| Cross-Origin-POSTs werden strenger geprüft | die Vorschau bettet die Wiedergabeseite von MediaMTX selbst ein, ihr Verbindungsaufbau bleibt damit beim selben Origin; `webrtcAllowOrigins` ist in der Vorgabe weiter `["*"]` |
| `authHTTPExclude` und `authJWTExclude` veraltet, nicht mehr in der Vorgabedatei | nicht gelesen |
| MoQ-Versionen: `moqt-16` entfällt, `moqt-23` neu | Version wird unverändert angezeigt |

Keine dieser Änderungen betrifft ein vom Monitor gelesenes Feld.

Änderungen in MediaMTX v1.22.0 und ihr Umgang im Monitor (v1.22.1 ändert die
API nicht):

| Änderung | Umgang im Monitor |
|---|---|
| `forwardDestCount` je Pfad | bei `0` entfällt die Abfrage der Forward-Ziele; die leere Liste gilt als belegt. Fehlt der Wert, wird wie bisher abgefragt |
| `readerCount` je Pfad, neue Endpunkte `/v3/paths/readers/list` und `/get`; das eingebettete `readers`-Array ist veraltet, bleibt aber vollständig | das Array wird weiter genutzt; nur wenn es fehlt oder weniger Einträge als `readerCount` hat, liest der Collector die paginierte Liste |
| `recording` je Pfad: ein Recorder ist aktiv | als `recording` im Snapshot, im Dashboard als Kennzeichen „REC“; kein Nachweis geschriebener Dateien |
| RTSP-Sessions: `transportProtocol` und `transportProfile` ersetzen die veralteten `transport` und `profile` | neue Namen haben Vorrang, die alten dienen als Rückfall; normalisiert als `transport` und `transport_profile` |
| `search`-Parameter für Pfadlisten, Endpunkte zum Trennen von RTSP-Verbindungen | nicht genutzt: der Monitor liest alle Pfade und steuert nichts |

`srtMinLatency` (seit v1.21.4) ist eine Konfigurationsgrenze: Die Latenz jeder
SRT-Verbindung ist das Maximum aus diesem Wert und dem Wunsch des Clients. Der
Monitor liest sie nicht; die angezeigte SRT-Latenz ist der für die Verbindung
ausgehandelte Wert (`msReceiveTsbPdDelay` bzw. `msSendTsbPdDelay`).

Änderungen in MediaMTX v1.21.3 und ihr Umgang im Monitor:

| Änderung | Umgang im Monitor |
|---|---|
| `expiresAt` in HLS-, MoQ-, RTMP-, RTSP-, SRT- und WebRTC-Sessions; Sessions enden beim JWT-Ablauf | angezeigt als „Session endet: in …“ |
| `user` in MoQ-Sessions (andere Protokolle hatten es bereits) | im Snapshot, nicht angezeigt |
| Forward-Ziele werden beim Neuladen über ihre Konfiguration statt ihre Position zugeordnet | Identität ist die native `id`, `pos` nur Anzeige |
| `duration` in fMP4-Aufnahmesegmenten (`null` bei MPEG-TS) | nicht genutzt: `/v3/recordings/*` öffnet dafür jede Segmentdatei; als Dauerabfrage zu teuer |
| MoQ-Versionen `moqt-20` bis `moqt-22` | Version wird unverändert angezeigt |
| `/v3/config/internal-users/*` | nicht genutzt: Konfigurationsverwaltung, außerhalb des Monitorzwecks |

Keine Änderung entfernt ein vom Monitor gelesenes Feld. Veraltete Felder
liest der Monitor nicht (`ready`, `tracks`, `bytesReceived`/`bytesSent`
außerhalb von SRT, `conf` und `protocol` der Forward-Ziele) oder nur als
Rückfall für ältere Versionen (`readers`, RTSP-`transport` und `profile`).

## Datenoberflächen von MediaMTX

- **Control API:** mit `api` zu aktivieren (standardmäßig aus), Adresse
  `apiAddress`, Standard `:9997`. Der Monitor benötigt sie und nutzt sie
  ausschließlich lesend; die Control API selbst hat auch schreibende
  Operationen.
- **Metrics:** `metrics` aktiviert unter `metricsAddress` (Standard `:9998`)
  einen Prometheus-Endpunkt. Der Monitor liest ihn nicht: Er bietet keine
  statischen Quellen, keine Aufnahmen und keine `typeSpecific`-Werte der
  Forward-Ziele. Sein einziger Vorteil wären alle Forward-Ziele in einem
  Aufruf (`?type=forward_dests`); dafür lohnt sich keine zweite Datenquelle mit
  eigener Aktivierung und Berechtigung.
- **pprof** (`pprofAddress`, Standard `:9999`) dient der Prozessdiagnose und
  ist keine Metrikquelle des Monitors.
- **Logs** dienen der Fehlerdiagnose; der Monitor parst sie nicht.

Parameter wie `writeQueueSize`, `udpReadBufferSize` und `udpMaxPayloadSize`
sind MediaMTX-Konfiguration und keine vom Monitor erfassten Transportmetriken.

## Pfade und Zuordnung

`/v3/paths/list` liefert die Zuordnung von Source und Readern zu ihren
protokollspezifischen IDs. Der Collector übernimmt `tracks2` vollständig und
bildet daraus die kompakte Codec-Liste `tracks` für die Oberfläche. Außerdem
erfasst er `inboundBytes`, `outboundBytes` und `inboundFramesInError`; die
geprüfte Version steht als `mediamtxVersion` im Pfadmodell. `availableTime` und
`onlineTime` (seit wann verfügbar bzw. online; `null`, solange nicht) sowie
`confName` (der Konfigurationseintrag, der den Pfad erzeugt hat, etwa ein Regex
oder `all_others`) werden unverändert übernommen, ab v1.22 außerdem
`recording`; fehlt es, bleibt der Aufnahmestatus unbekannt. Das Dashboard zeigt
„AKTIV seit …“, beide Zeitpunkte im Tooltip und `confName` nur, wenn er vom
Pfadnamen abweicht. Für Verbindungen zeigt es `userAgent` für alle Protokolle
und `expiresAt` als „Session endet: in …“. Alle Texte werden HTML-escaped;
fehlende Felder entfallen. Für die Vorschau ist `available` maßgeblich;
`online` ist ein davon getrennter Zustand.

Die Verbindungsdetails werden über diese Listen aufgelöst:

| Protokoll | Path-Typ | Control API | erfasste Daten |
|---|---|---|---|
| SRT | `srtConn` | `/v3/srt/conns/list` | vollständiges Detailobjekt, native Empfangs-/Senderate, Transport-RTT, native SRT-Zähler |
| RTMP | `rtmpConn` | `/v3/rtmp/conns/list` | vollständiges Detailobjekt, unter anderem `state`, `path`, `remoteAddr`, `userAgent`, `inboundBytes`, `outboundBytes` und `outboundFramesDiscarded` |
| RTMPS | `rtmpsConn` | `/v3/rtmps/conns/list` | wie RTMP, getrennt nach sicherem Listener |
| RTSP | `rtspSession` | `/v3/rtsp/sessions/list` | Session, Bytes sowie RTP-/RTCP-Zähler, Verlust, Fehler und Jitter |
| RTSPS | `rtspsSession` | `/v3/rtsps/sessions/list` | wie RTSP, getrennt nach sicherem Listener |
| WebRTC / WHIP | `webRTCSession` | `/v3/webrtc/sessions/list` | Session, Bytes, RTP-/RTCP-Zähler, Verlust, Jitter, ICE-Kandidaten, PeerConnection-Status und verworfene Ausgangsframes |
| HLS Reader | `hlsSession` | `/v3/hls/sessions/list` | Reader-Session, Remote-Adresse, User-Agent, CDN-Kennung (`isCDN`) und `outboundBytes` |
| MoQ | `moqSession` | `/v3/moq/sessions/list` | Session, Zustand, Version, Transport, Remote-Adresse sowie ein- und ausgehende Bytes |

Die Detailobjekte stehen im Snapshot unter `details`; das heißt nicht, dass
das Dashboard jedes Feld darstellt. Vorher entfernt `index_details` zentral
Felder, die Zugangsdaten tragen können: `query` (URL-Parameter wie `user`,
`pass` oder `jwt`) und jedes Feld, dessen Name `pass`, `token`, `secret`,
`jwt` oder `credential` enthält. Diese Werte erreichen weder Redis noch die
JSON-Ausgabe noch `/api/streams`.

MediaMTX liefert Listen seitenweise (standardmäßig 100 Einträge) und meldet
die Seitenzahl in `pageCount`. Der Collector liest Pfade, Verbindungs- und
Sitzungslisten, HLS-Muxer und Forward-Ziele vollständig und fragt weitere
Seiten nur ab, wenn `pageCount` sie meldet. Verschiebt sich die Pfadliste
zwischen zwei Seitenabrufen, übernimmt er einen doppelt gelieferten Pfad nur
einmal.

RTSP- und RTSPS-RTP-/RTCP-Daten stammen aus den Session-Endpunkten. Die
Reader-Typen `rtspConn` und `rtspsConn` werden über ihre Connection-Listen
aufgelöst; deren Objekte ersetzen die RTP-/RTCP-Zähler der Sessions nicht.

Das WebRTC-Sessionobjekt enthält insbesondere `inboundRTPPackets`,
`inboundRTPPacketsJitter`, `inboundRTPPacketsLost`, `inboundRTCPPackets`,
`outboundRTPPackets`, `outboundRTCPPackets`, `outboundFramesDiscarded`,
`localCandidate`, `remoteCandidate`, `state` und `peerConnectionEstablished`.
Diese Rohdetails stehen im Snapshot; das Dashboard visualisiert sie nicht
vollständig.

Neben den HLS-Sessions liefert `GET /v3/hls/muxers/list` eigene
Muxer-Telemetrie: `created`, `lastRequest`, `outboundBytes`,
`outboundFramesDiscarded` und `path`. Der Collector lädt den Endpunkt, sobald
eine aktive `hlsSession` referenziert wird, und ordnet Muxer ausschließlich
über `path` zu. Muxer-Discard wird reset-sicher in 10-s-/60-s-Fenstern geführt
und bleibt ein Muxer-/Pfadwert, kein Verlust eines einzelnen Browsers.

## Statische Quellen

Pfade, deren Quelle MediaMTX selbst bezieht, melden in `/v3/paths/list` einen
Quelltyp mit der Endung `Source` (etwa `rtspSource`, `srtSource`,
`hlsSource`) und eine leere `id`. Dafür gibt es keine Liste, sondern
`GET /v3/paths/static-sources/get/{name}`. Der Collector fragt ihn nur für
solche Pfade ab, standardmäßig alle `static_source_refresh_seconds` (5 s), und
hält das Ergebnis bis zur nächsten Abfrage.

Übernommen werden `state` (`idle`, `running`, `error`), `created` und die
nativen Transportwerte aus `typeSpecific`. `lastError` erscheint als
`last_error` nur gefiltert: URLs, Benutzerangaben und Query-Werte werden
entfernt, weil Quell-URLs Zugangsdaten enthalten können. Pull-Quellen über
RTSP, SRT, WebRTC, RTMP und MoQ verwenden die Auswertung des gleichartigen
Verbindungstyps (`connection_type`), also etwa Jitter und Verlustfenster wie
eine RTSP-Session oder RTT, Latenz und SRT-Ereignisse wie eine
SRT-Verbindung. HLS-, MPEG-TS-, RTP- und RPi-Kamera-Quellen liefern nur Zustand
und Zeitpunkt. Die Eingangsrate stammt aus dem Pfadzähler `inboundBytes`, bei
SRT aus `mbpsReceiveRate`. Antwortet der Endpunkt mit einem Fehler, bleiben die
Quelldetails bis zur nächsten erfolgreichen Abfrage leer; veraltete Werte
werden nicht weiter angezeigt.

## Umfang in Snapshot und Dashboard

- **SRT:** Der Snapshot enthält die nativen Transportwerte und daraus
  gebildete Kurzzeitmetriken einschließlich RTT-p50, p95 und Variation. Das
  Dashboard zeigt RTT, TSBPD-Latenz, Loss, Retransmissions, Drop, Belated und
  Undecrypt sowie einen Trend für aktuelle RTT und Variation; p50 und p95
  erscheinen nicht separat. Es stellt die RTT-/Latenz-Beziehung dar und
  klassifiziert SRT-Ereignisfenster als `OK`, `WARN`, `CRIT` oder `RECENT`.
- **RTMP/RTMPS:** Rate, Bytes und Alter sowie ein Bitratenverlauf. Für Reader
  werden Frame-Discard-Fenster gebildet; dazu kommt eine begrenzte, nur
  eindeutig zuordenbare Anzeige der Verbindungsstabilität.
- **RTSP/RTSPS:** Session-Publisher zeigen Transport, Jitter samt Verlauf sowie
  Loss, RTP Error und RTCP Error in 10-s-/60-s-Fenstern. Session-Reader zeigen
  `Reported Loss` und Discard in denselben Fenstern. `rtspConn` und
  `rtspsConn` haben nicht dieselbe Tiefe.
- **WebRTC:** Publisher zeigen nativen Jitter samt Verlauf, eingehenden
  RTP-Verlust, PeerConnection-Status und ICE-Kandidaten. Reader zeigen nur
  verworfene Ausgangsframes sowie Peer/ICE; Reader-RTT, -Loss oder -Jitter
  werden nicht ergänzt.
- **HLS:** je Session ein aus der Verbindungshistorie abgeleiteter
  `TX Ø10s`, Bytes, Alter, User-Agent und CDN-Kennung; der aktuelle Pollwert
  bleibt im Snapshot und im Tooltip. Pfadbezogene Muxerwerte erscheinen genau
  einmal pro OUT-Spalte; Last Request relativ, der native ISO-Wert im Tooltip.
- **MoQ:** neben den gemeinsamen Richtungswerten die nativen Felder Transport,
  Version und State; RTT, Jitter oder Loss werden nicht abgeleitet.

MediaMTX liefert mehr protokollspezifische Rohfelder, als das Dashboard
eigens darstellt.

Nicht-SRT-Gesamtzähler werden nur als kurzlebiger Messzustand gehalten. Der
Snapshot enthält reset-sichere Intervallwerte und die daraus gebildeten
10-s-/60-s-Summen. Ein Zählerrücksprung erzeugt keinen negativen Wert; eine
neue Connection-ID beginnt mit eigener Baseline. SRT verwendet seinen eigenen
Health-State und seine Fenster.

## Raten und SRT-Metriken

Bitraten entstehen aus Byte-Deltas und Messzeit-Deltas und werden in Redis
geglättet. Bei SRT haben `mbpsReceiveRate` und `mbpsSendRate` Vorrang. Die
SRT-Zähler `bytesReceived` und `bytesSent` sind SRT-spezifisch und nicht mit
den gleichnamigen veralteten Feldern anderer API-Objekte zu verwechseln.

`mbpsLinkCapacity` ist laut MediaMTX die geschätzte Kapazität der Verbindung
in Mbit/s. Der Monitor übernimmt sie als `link_capacity_mbps`; das Dashboard
nennt sie `SRT est. Link`. Sie ist weder garantierte nutzbare Bandbreite noch
Reserve oder Headroom.

`packetsReceivedRetrans`, `packetsReceivedLoss`, `packetsReceivedDrop`,
`packetsReceivedBelated`, `packetsReceivedUndecrypt`, `packetsRetrans`,
`packetsSendLoss` und `packetsSendDrop` sind Gesamtzähler der SRT-Verbindung.
Der Monitor bildet daraus reset-sichere Ereignisdeltas je Collector-Intervall;
die Kurzzeithistorie speichert diese Intervallwerte und summiert sie für 10-s-
und 60-s-Fenster, ohne erneut Deltas zu bilden.

Für SRT-Reader und SRT-Forward-Ziele zählt `outboundFramesDiscarded` die
Media-Einheiten, die MediaMTX nicht in die volle Ausgangsqueue einreihen
konnte. Der Monitor führt daraus `discarded_frames` in denselben Fenstern; das
Dashboard zeigt die Fenster, den kumulativen Wert nur im Tooltip, und wertet
Frame Discard in „SRT Impact“ wie Send Drop als kritisch. `msSendBuf`
erscheint für OUT als `Send Buffer`: noch nicht bestätigte Daten im
Sendepuffer, die steigen, wenn sich der Ausgang staut. Bewusst nicht angezeigt
werden `msReceiveBuf` (beim Empfänger im Normalbetrieb etwa gleich der
TSBPD-Latenz), `packetsFlightSize` (folgt aus RTT und Rate),
`mbpsMaxBW` (konfigurierte Grenze, kein Messwert) und
`packetsReceivedAvgBelatedTime` (nur mit Belated-Paketen aussagekräftig, deren
Anzahl schon angezeigt wird). Die Rohwerte bleiben unter `details`.

`msRTT` wird als `transport_rtt_ms` normalisiert. Für einen Publisher (IN)
wird `msReceiveTsbPdDelay` als `srt_latency_ms` übernommen, für einen Reader
(OUT) `msSendTsbPdDelay`. Andere Protokolle erhalten keine künstliche
RTT-Ersatzmetrik, und fehlende Metriken werden weder durch ICMP noch durch
RTCP- oder libsrt-Abfragen an Endgeräten ersetzt.

### SRT-Bewertung

Der Snapshot enthält Messwerte, keine Stufen. Das Dashboard bewertet zwei
Dinge getrennt; die Regeln gelten auch für andere Anwendungen, die Werte aus
dem [Redis-Vertrag](ARCHITECTURE.md#redis-vertrag-für-lesende-konsumenten) in
Stufen einteilen.

**Latenzreserve:** Verhältnis der SRT-/TSBPD-Latenz zur Transport-RTT
(`srt_latency_ms / transport_rtt_ms`). Das Dashboard zeigt es als
`RTT / SRT-Latenz × 100`, im Tooltip zusätzlich als Multiplikator.

| Reserve | Stufe |
|---|---|
| ab `4 × RTT`, auch bei RTT 0 | unauffällig (grün) |
| ab `3 × RTT` | Warnung (gelb) |
| darunter | kritisch (rot) |

Die Stufe bewertet nur die Dimensionierung dieser Latenzreserve. Sie ist keine
Aussage über die allgemeine Verbindungs- oder Streamgesundheit; Loss, Drop,
Belated, Retransmissions sowie RTT-Trend und -Volatilität bleiben getrennte
Messwerte.

**SRT-Ereignisse („SRT Impact“):** Die erste zutreffende Zeile zählt.

| Ereignisse im Fenster | Stufe |
|---|---|
| in 10 s Drop, Belated oder Undecrypt; bei OUT Send Drop oder Frame Discard | `CRIT` |
| in 10 s Loss oder Retransmissions | `WARN` |
| nur in 60 s irgendein Ereignis | `RECENT` |
| alle Werte in 10 s und 60 s gemessen und 0 | `OK` |
| Werte fehlen | `—`, unbekannt |

## RTMP und RTMPS

Für RTMP- und RTMPS-Verbindungen übernimmt der Snapshot die in der
Verbindungshistorie gespeicherten `rx_mbps`- bzw. `tx_mbps`-Samples als
`rate_history`, getrennt nach Connection-ID; fehlende Raten erscheinen als
Lücken, nicht als Nullwerte.

Der Reader-Zähler `outboundFramesDiscarded` zählt Media-Einheiten, die MediaMTX
nicht in die volle Ausgangsqueue des Readers einreihen konnte. Der Collector
bildet nur innerhalb derselben Connection-ID reset-sichere
`frame_discard_delta`-Werte; die Historie summiert sie unter
`window_metrics.frame_discard.10s` und `.60s`. Der kumulative Wert bleibt unter
`details.outboundFramesDiscarded`. Die Deltas sind weder Packet Loss noch
TCP-Retransmissionen noch ein Beweis für sichtbare Bildfehler.

Ein kurzlebiger Lifecycle-State (120 s TTL je Pfad, Rolle und Protokoll)
meldet ausschließlich beobachtete Wechsel der Connection-ID. Publisher sind je
Pfad eindeutig. Reader werden nur zugeordnet, wenn für denselben Remote-Host
ohne ephemeren Port genau eine Verbindung aktiv ist; parallele oder
mehrdeutige Readergruppen erhalten keine Stabilitätsaussage. Ein
Collector-Neustart setzt eine neue Baseline ohne künstlichen Wechsel.

## Forward-Ziele

Für jeden Pfad fragt der Collector `/v3/paths/forward-dests/list?path=<name>`
ab, standardmäßig alle `forward_refresh_seconds` (5 s). Meldet die Pfadliste
`forwardDestCount` 0 (ab v1.22), entfällt die Abfrage; die leere Liste ist
dann eine belegte Messung, und ein laufender Übertragungsbeleg endet. Bei
einem positiven, fehlenden oder ungültigen Wert wird die vollständige Liste
gelesen; der Zähler ist kein Übertragungsnachweis. Der Snapshot enthält
`id`, `pos`, `type`, `state`, `outboundBytes` und `created` sowie unter
`details` die nativen Transportwerte aus `typeSpecific`. Konfiguration
(`conf`), URLs, `lastError`, Zugangsdaten und die Zieladresse (`remoteAddr`,
ICE-Kandidaten) erreichen weder API noch Frontend. Das veraltete Feld
`protocol` wird nicht gelesen. Die Prometheus-Metriken `forward_dests` und
`forward_dests_outbound_bytes` werden nicht zusätzlich abgefragt.

MediaMTX definiert für `state` nur `idle`, `forwarding` und `error`; Zustände
wie `reconnecting` oder `inactive` erfindet der Monitor nicht. Identität eines
Ziels ist die native `id`: Seit v1.21.3 behält ein unverändertes Ziel bei einer
Konfigurationsänderung seine `id`, während `pos` der neuen Reihenfolge folgt;
ein geändertes Ziel erhält eine neue `id` und eine neue Baseline.

Aus `outboundBytes` entsteht je Abfrage eine Ausgangsrate über das
Abfrageintervall; bei SRT hat `mbpsSendRate` Vorrang. Jeder Forward-Typ
verwendet die Auswertung des gleichartigen Verbindungstyps: SRT wie ein
SRT-Reader (RTT, TSBPD-Latenz, Send Loss, Retrans, Send Drop, Sendepuffer),
RTSP wie ein RTSP-Session-Reader (gemeldeter Verlust), WebRTC wie ein
WebRTC-Reader (verworfene Frames, Peer), RTMP und MoQ nur mit Rate und Bytes.
Die Intervallwerte laufen in dieselbe Kurzzeithistorie; zusätzliche
API-Aufrufe entstehen nicht.

Aus `state` und dem Wachstum von `outboundBytes` zwischen zwei erfolgreichen
Abfragen bewertet der Collector je Ziel einen Übertragungsbeleg
(`transmission`); je Pfad sagt `forward_observation`, ob die Liste erfolgreich
abgefragt wurde. Eine fehlgeschlagene Abfrage erscheint als `error`, nicht als
leere Liste. Regeln und Felder:
[Redis-Vertrag](ARCHITECTURE.md#redis-vertrag-für-lesende-konsumenten).

Das Dashboard zeigt Forward-Ziele unter OUT neben den Readern, ausschließlich
aus den bereinigten `forwardDestinations` und mit den von MediaMTX gelieferten
Zuständen.

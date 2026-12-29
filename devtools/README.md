# devtools – Prüfung, Dev-Deployment und Release

Hilfsskripte für die Entwicklung des MediaMTX Monitor und der dazugehörige
Arbeitsablauf.

## verify.sh

Der gemeinsame lokale Prüfpfad:

```bash
./devtools/verify.sh
```

Er führt die Python-Unit-Tests, eine Python-Syntaxprüfung, die
JavaScript-Renderer-Tests, eine Syntaxprüfung der Shell-Skripte, `shellcheck` (falls installiert) und die
Whitespace-Prüfung von Git aus. Er deployt nichts, committet nichts und pusht
nichts.

Ablauf einer Änderung:

1. Die zuständige Dokumentation lesen (Verweise in der README unter
   „Documentation“).
2. Ändern und `./devtools/verify.sh` ausführen. Bei reinen
   Dokumentationsänderungen darf der Lauf entfallen, wenn er den geänderten
   Bereich nicht prüft.
3. Den vollständigen `git diff` und `git status --short` lesen: Jede Änderung
   hat einen Zweck, keine unbeabsichtigte Produkt-, Konfigurations- oder
   Deploymentänderung ist enthalten.
4. Im Pull Request nennen, was geprüft wurde, was nicht und welche Risiken
   bleiben. Ein erfolgreicher Lauf ersetzt die fachliche Bewertung nicht.

Für die Renderer-Tests braucht `verify.sh` das Kommando `node`; `npm` ist
nicht nötig. Node.js ist keine Laufzeitabhängigkeit: Eine Installation liefert
die statischen Frontend-Dateien unverändert aus.

## Entwicklungsinstallation

Entwickelt wird im Git-Checkout, etwa `~/mediamtxMonitor`. Zum Ausprobieren
dient eine normale Installation auf einer eigenen Test- oder
Entwicklungsmaschine unter `/opt/mediamtx-monitoring-backend`. Dateien unter
`/opt` werden nicht direkt bearbeitet; der Checkout ist die Quelle.

```text
~/mediamtxMonitor  →  deploy-dev.sh  →  /opt/mediamtx-monitoring-backend  →  Browser
```

Ersteinrichtung auf einer frischen Maschine (`install.sh` bricht ab, wenn der
Monitor schon installiert ist):

```bash
git clone https://github.com/richtertoralf/mediamtxMonitor.git ~/mediamtxMonitor
cd ~/mediamtxMonitor
sudo ./install.sh
./devtools/deploy-dev.sh --dry-run   # erwartet: „Keine deploybaren Änderungen gefunden.“
```

## deploy-dev.sh

Ein Dev-Deployment setzt eine geprüfte Änderung voraus.

```bash
./devtools/deploy-dev.sh --dry-run   # nur vergleichen, verändert nichts
./devtools/deploy-dev.sh             # übertragen
```

Der zweite Aufruf verwendet `sudo`, schreibt außerhalb des Repositories und
kann Dienste neu starten. Übertragen werden:

```text
bin/                  → /opt/mediamtx-monitoring-backend/bin/
static/               → /opt/mediamtx-monitoring-backend/static/
config/collector.yaml → /opt/mediamtx-monitoring-backend/config/collector.yaml (nur wenn sie fehlt)
VERSION               → /opt/mediamtx-monitoring-backend/VERSION
Commit, Branch, lokale Änderungen → /opt/mediamtx-monitoring-backend/REVISION
systemd/mediamtx-api.service       → /etc/systemd/system/mediamtx-api.service
systemd/mediamtx-collector.service → /etc/systemd/system/mediamtx-collector.service
systemd/mediamtx-system.service    → /etc/systemd/system/mediamtx-system.service
```

`__pycache__/` und `*.pyc` werden ignoriert.

Die installierte `collector.yaml` gehört dem Betreiber und bleibt unverändert;
eine Abweichung von der Vorlage zeigt das Skript als Diff unter „nur Hinweis“.
Fehlt die Datei, legt es sie aus der Vorlage an.

`REVISION` beschreibt danach den Checkout, einschließlich nicht committeter
oder nicht versionierter Dateien (`dirty=yes`). `mediamtx-monitor --version`
zeigt damit den tatsächlich installierten Stand, und `--upgrade` ersetzt ein
Dev-Deployment mit lokalen Änderungen immer; zu `main` führt
`sudo MEDIAMTX_MONITOR_BRANCH=main mediamtx-monitor --upgrade` zurück
([Version und Upgrade](../docs/INSTALLATION.md#version-und-upgrade)).

Die drei Monitor-Units werden nur bei inhaltlichen Abweichungen installiert;
danach lädt das Skript systemd einmal neu. Bei Änderungen an Backend,
`collector.yaml` oder einer Unit startet es die Monitor-Dienste neu; bei reinen
Frontend-Änderungen genügt ein Browser-Reload. `mediamtx.service` und die
MediaMTX-Konfiguration verwaltet es nicht.

Nicht übertragen werden `config/monitor-preview-path.yml` (nur von
`install.sh` für die `mediamtx.yml` verwendet), `requirements.txt`,
`install.sh` und `uninstall.sh`. Eine geänderte `requirements.txt` erfordert
eine eigene Aktualisierung der venv unter
`/opt/mediamtx-monitoring-backend/venv`, etwa per
`sudo mediamtx-monitor --upgrade` nach dem Merge.
Die Installationsmarke bleibt unverändert: Dateien, die ein Dev-Deployment neu
hinzufügt, entfernt der Uninstaller erst nach dem nächsten Upgrade, vorher
listet er sie als nicht eindeutig.

## e2e-streams.sh

Ende-zu-Ende-Prüfung mit echten FFmpeg-Sendern, ausschließlich in einer
isolierten Testinstanz mit MediaMTX, Monitor und `ffmpeg`:

```bash
./devtools/e2e-streams.sh --test-instance
```

Das Skript veröffentlicht Testpfade per RTMP (Bild und Ton sowie nur Bild),
SRT und RTSP (Bild und Ton), verbindet einen RTMP-Leser und vergleicht für
jeden Pfad MediaMTX (`/v3/paths/get`) mit der Monitor-API (`/api/streams`):
Verfügbarkeit, Quelltyp, Spuren und Leser. Danach beendet es den RTMP-Sender
und verbindet ihn neu. Exit 0 nur, wenn beide Seiten jedes Mal
übereinstimmen. Abweichende Adressen setzen `MEDIAMTX_API`, `MONITOR_API` und
`READER_HOST`. Weil es Pfade in MediaMTX erzeugt, verlangt es
`--test-instance` und gehört nicht auf eine Produktionsinstanz.

## Release

Änderungen kommen über Pull Requests nach `main`; nicht jeder Merge erhöht die
Version. `mediamtx-monitor --upgrade` installiert den neuesten Stand von
`main` und erkennt ihn am Commit. Ein Release markiert einen geprüften Stand:

1. Auf einem Branch `VERSION` und das Versions-Badge der README erhöhen
   (`tests/test_readme_badges.py` prüft die Übereinstimmung), Pull Request
   prüfen und mergen. Die Stufe bestimmt die Versionsregel in
   [AGENTS.md](../AGENTS.md#versioning). Zur Prüfung gehört `e2e-streams.sh`
   in einer Testinstanz.
2. Den Merge-Commit auf `main` mit einem annotierten Tag `vX.Y.Z` markieren
   und den Tag pushen. Tags werden nicht verschoben.
3. Ein GitHub Release zu diesem Tag mit den Änderungen seit dem letzten
   Release veröffentlichen.

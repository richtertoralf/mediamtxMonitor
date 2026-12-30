# MediaMTX Monitor

[![Version](https://img.shields.io/badge/version-0.11.0-blue)](VERSION)
[![License](https://img.shields.io/github/license/richtertoralf/mediamtxMonitor)](LICENSE)
[![MediaMTX](https://img.shields.io/badge/MediaMTX-%E2%89%A5%201.21.0-informational)](docs/MEDIAMTX_DATA.md)

MediaMTX Monitor is a lean, read-only web dashboard for
[MediaMTX](https://github.com/bluenviron/mediamtx). It shows at a glance
which streams are running, who publishes and who reads them, where MediaMTX
forwards them, and how bitrates and transport metrics develop, together with
the load of the host. All stream data comes from the MediaMTX Control API; the
monitor never controls streams and never changes MediaMTX.

MediaMTX Monitor is an independent open-source project, initiated and
maintained by RICHTER.PROJECTS. MediaMTX itself is developed by
[bluenviron](https://github.com/bluenviron).

![MediaMTX Monitor dashboard](MediamtxMonitor.png)

The dashboard and the detailed documentation in `docs/` are currently in
German.

## Features

- All MediaMTX paths with their publisher (IN), readers and forward
  destinations (OUT), tracks and codecs, online time and data age.
- Bitrates and protocol-native transport metrics with short histories and
  10 s / 60 s event windows, deepest for SRT.
- Forward destinations with a transmission check: MediaMTX state plus growing
  outbound bytes. The dashboard shows LIVE only with this evidence.
- A "Was sendet" band below the top bar names every path whose forwarding is
  sending, with the target types but never their addresses.
- Recording status per path as reported by MediaMTX 1.22 or newer (REC).
- Distinct dashboard states for a stopped stream (the card stays with the time
  of loss and disappears after six minutes without the stream, configurable),
  stale collector data and a lost browser connection.
- Optional low-bandwidth browser preview per stream over WebRTC; MediaMTX
  starts an FFmpeg transcoder only while a preview is open.
- Dark and light display, chosen per browser.
- Host metrics: CPU per core including steal and I/O wait, CPU pressure (PSI),
  memory, disk and network.
- Read-only HTTP API and a versioned Redis contract for other applications.
- Management command: `mediamtx-monitor --help | --version | --status | --check | --upgrade`,
  with exit codes for scripts.

## Supported MediaMTX versions and protocols

MediaMTX **v1.21.0 or newer** is required; a fresh installation gets v1.23.0.
The collector checks the running version through `/v3/info` and rejects older
or unknown versions.

| Protocol | What the monitor shows |
|---|---|
| SRT | rates, transport RTT with trend, TSBPD latency and its ratio to RTT, estimated link capacity, loss, retransmissions, drops, belated and undecryptable packets, send buffer, discarded frames |
| RTMP / RTMPS | rates, bytes, bitrate history, discarded frames for readers, observed connection changes |
| RTSP / RTSPS | jitter, packet loss, RTP and RTCP errors, reported loss for readers |
| WebRTC / WHIP | jitter, RTP loss, peer connection state, ICE candidates, discarded frames |
| HLS | per-session average output rate, user agent, CDN marker, muxer data per path |
| MoQ | transport, version, state, bytes |
| Static sources | state and the metrics of the matching connection type |

Metrics that MediaMTX does not provide are not replaced by own measurements.
Field-level details and version dependencies:
[docs/MEDIAMTX_DATA.md](docs/MEDIAMTX_DATA.md).

## How it works

```text
MediaMTX Control API → Collector → Redis → FastAPI → Browser
```

The collector reads the Control API about once per second, normalizes the
data, computes rates and metric windows, and writes a snapshot plus a short
history to Redis. FastAPI serves the snapshot at `GET /api/streams` and the
Vanilla JavaScript dashboard, which polls over HTTP. Three systemd services
run under their own account `mediamtxmon`, separate from `mediamtx.service`.
Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Installation

Requirements: a Debian-based system with apt and systemd (Debian, Ubuntu,
Raspberry Pi OS) on amd64 or arm64; 32-bit ARM is detected but untested. The
only prerequisite is `git` (`sudo apt install git`); the installer sets up
everything else.

```bash
git clone https://github.com/richtertoralf/mediamtxMonitor.git
cd mediamtxMonitor
sudo ./install.sh
```

Without MediaMTX on the host, the installer sets up MediaMTX together with the
monitor. An existing complete MediaMTX installation is checked and reused
without changes; it needs the Control API, WebRTC and the monitor's preview
rule.

Check the installation and open the dashboard at `http://<server-ip>:8080/`:

```bash
mediamtx --version
mediamtx-monitor --version
mediamtx-monitor --status
```

Platforms, reuse of an existing MediaMTX, endpoints, paths, services and
ports: [docs/INSTALLATION.md](docs/INSTALLATION.md).

> **Security:** The dashboard and the monitor API have no built-in
> authentication and serve plain HTTP on port 8080. Do not expose this port to
> the public internet. Run the monitor in a network you control, for example a
> LAN, a management VLAN or VPN, or behind a reverse proxy with HTTPS and
> authentication.

## Updating

| Component | Check version | Update |
|---|---|---|
| MediaMTX | `mediamtx --version` | `sudo mediamtx --upgrade` (MediaMTX's own command), then restart MediaMTX |
| MediaMTX Monitor | `mediamtx-monitor --version` | `sudo mediamtx-monitor --upgrade` |

The monitor upgrade installs the current state of its branch (usually
`main`) when version or commit differ, builds it next to the installation,
verifies it and rolls back on failure. It then upgrades the installed packages
the monitor needs, including `redis-server` (a package update may briefly
restart Redis), and reports success only if Redis is reachable and the
monitor services work afterwards. It keeps your configuration and never
touches MediaMTX, its configuration or Redis data. You decide when to
upgrade.
[Version and upgrade](docs/INSTALLATION.md#version-und-upgrade).

## Configuration

One file configures the whole monitor:
`/opt/mediamtx-monitoring-backend/config/collector.yaml`. The installer
creates it from [`config/collector.yaml`](config/collector.yaml) and fills in
the MediaMTX Control API and preview addresses. Afterwards it belongs to you;
upgrades leave it unchanged.

```bash
sudo editor /opt/mediamtx-monitoring-backend/config/collector.yaml
mediamtx-monitor --check             # effective values with their origin
sudo systemctl restart mediamtx-api mediamtx-collector mediamtx-system
```

For example, `frontend.inactive_card_timeout_seconds` sets how long the
dashboard keeps the card of a stream that stopped: in seconds, default `360`
(six minutes); `0` keeps it until it is dismissed or the page is reloaded.
Without the setting, existing installations use the default.

All settings with defaults and which service reads them:
[Configuration](docs/INSTALLATION.md#konfiguration).

## Uninstalling

```bash
sudo mediamtx-monitor --uninstall           # program; collector.yaml stays
sudo mediamtx-monitor --uninstall --purge   # also configuration and account
```

Both show the affected paths and ask before deleting. Only files the
installation recorded as its own are removed; anything else stays and is
listed. MediaMTX and Redis always stay, with their data. Details:
[Uninstalling](docs/INSTALLATION.md#deinstallation).

## Interfaces for other applications

- **HTTP API:** `GET /api/streams` returns the current snapshot, its age, the
  MediaMTX version and host metrics
  ([fields](docs/ARCHITECTURE.md#http-api)).
- **Redis contract v1:** a coherent, versioned stream snapshot and the host
  metrics, with units, measurement times, validity and a transmission check
  per forward destination
  ([contract](docs/ARCHITECTURE.md#redis-vertrag-für-lesende-konsumenten)).

Both are read-only and change only in a compatible way.

## Documentation

- [Installation and operation](docs/INSTALLATION.md)
- [Architecture, Redis contract and HTTP API](docs/ARCHITECTURE.md)
- [MediaMTX data model](docs/MEDIAMTX_DATA.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Development, verification and release](devtools/README.md)

## Contributing

Bug reports, questions and ideas are welcome as
[GitHub issues](https://github.com/richtertoralf/mediamtxMonitor/issues).
For bugs, please include the output of `mediamtx-monitor --version`,
`mediamtx --version` and `mediamtx-monitor --status`, plus relevant lines from
`journalctl -u mediamtx-collector` or `journalctl -u mediamtx-api`.

Pull requests are welcome. Run the local checks before submitting:

```bash
./devtools/verify.sh
```

Conventions for code and documentation are in [AGENTS.md](AGENTS.md), the
development workflow in [devtools/README.md](devtools/README.md).

| Path | Content |
|---|---|
| `bin/` | collector, API, system monitor and backend modules |
| `static/` | Vanilla JavaScript dashboard and CSS |
| `config/` | configuration template and preview rule for MediaMTX |
| `systemd/` | units for MediaMTX and the monitor services |
| `cli-tools/` | standalone diagnostic scripts against the Control API |
| `tests/` | Python unit tests and JavaScript renderer tests |
| `devtools/` | verification and dev deployment |

## License

MediaMTX Monitor is released under the [MIT License](LICENSE). MediaMTX is a
separate project with its own license:
[bluenviron/mediamtx](https://github.com/bluenviron/mediamtx).

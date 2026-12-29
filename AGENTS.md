# Instructions for coding agents

These instructions apply to every coding agent working in this repository.
`CLAUDE.md` only points to this file. The facts themselves live in the
documentation listed below; this file does not repeat them.

## Purpose and limits

MediaMTX Monitor is a lean, strictly read-only monitoring tool for one
[MediaMTX](https://github.com/bluenviron/mediamtx) instance.

- Stream, connection and transport data come only from the MediaMTX Control
  API or from clearly defined derivations of it. Host metrics are a separate,
  local source. No own measurements against publishers, readers or devices.
- The monitor never controls streams and never changes MediaMTX, its
  configuration or the path sections of other applications. Only a fresh
  installation writes `mediamtx.yml` once.
- No integrations for specific other applications. Third parties use the
  documented interfaces: the HTTP API and the Redis contract.

## Follow MediaMTX

- Use MediaMTX field names, states and semantics; do not invent states,
  metrics or replacement measurements for data MediaMTX does not provide.
- When a new MediaMTX version appears, check new, changed and deprecated
  fields and record version dependencies in `docs/MEDIAMTX_DATA.md`.

## Documentation map

- `README.md`: overview, installation, update, configuration in short
- `docs/ARCHITECTURE.md`: components, data flow, Redis key schema, Redis
  contract, HTTP API, rules for changes; read before changing data flow or
  metric semantics
- `docs/MEDIAMTX_DATA.md`: MediaMTX fields used, per protocol, with version
  dependencies
- `docs/INSTALLATION.md`: platforms, installer, upgrade, configuration
- `docs/TROUBLESHOOTING.md`: diagnosis in operation
- `devtools/README.md`: verification, dev deployment, release

## Implementation

- Smallest robust solution. Prefer existing structure and patterns. No new
  service, layer, framework or dependency without a concrete benefit; no
  precautionary refactoring or building for hypothetical requirements.
- Code must run with the distribution Python of the supported systems
  (`docs/INSTALLATION.md`, currently 3.10 or newer); do not use newer language
  features. The installer and the upgrade manage the venv.
- Python: module docstring stating responsibility and what the module does
  not do; type hints for public functions; `pathlib`;
  `logger = logging.getLogger(__name__)` with parameterized messages; no
  connections or loops started on import; catch specific exceptions; Redis
  keys only through `bin/redis_keys.py`.
- JavaScript: Vanilla JS without a build step. External values reach the DOM
  only through `textContent` or `escapeHtml` (`static/js/format-utils.js`).
- Bash: `#!/usr/bin/env bash`, `set -euo pipefail`, quoted variables; scripts
  must pass `bash -n` and, where installed, `shellcheck`.
- New identifiers in English. Rename existing German identifiers only within
  a tested rework, never in bulk.

## Protect existing installations

- Keep the HTTP API and the Redis contract compatible; extend them only with
  additional fields. An incompatible change raises `contract_version` and is
  covered by `tests/test_redis_contract.py`.
- Upgrades keep `collector.yaml`, `mediamtx.yml` and Redis data. New settings
  need backward-compatible defaults.
- Credentials, stream keys and target URLs never reach Redis, the API or logs.

## Versioning

The highest level that applies to the changes since the last release decides;
when in doubt, the higher one.

- **Patch** `x.y.Z`: fixes and internal changes only. The monitor does what
  its documentation already says.
- **Minor** `x.Y.0`: something is added or behaves differently: a feature,
  setting, data field, interface, operating step or default. Existing
  configuration, data and interfaces keep working.
- **Major** `X.0.0`: something existing no longer works as before: reinstall,
  manual migration, or an interface that other software reads is removed or
  changes its meaning. Before 1.0.0 such a change raises the middle number;
  1.0.0 only on explicit request.

The release pull request names the level and the reason. The first sentence of
the release notes says what the upgrade requires. Published version numbers
stay as they are. `contract_version` counts on its own.

## Tests and verification

- Run `./devtools/verify.sh` and follow the workflow in `devtools/README.md`.
- Tests use fakes or temporary resources and never touch a running
  installation, unless an integration or runtime test is explicitly requested.
- Do not weaken or delete tests to make a change pass.

## Documentation

- Document only implemented behaviour. Update the responsible document in the
  same change; each statement has one place, other places link to it.
- No planning documents in the repository; priorities and plans live in
  GitHub issues, pull requests and milestones.

## Boundaries for agents

- Without explicit approval: no `sudo`, no changes outside the repository, no
  deployment (`devtools/deploy-dev.sh` without `--dry-run`), no installing
  dependencies, no commit, push, branch switch or merge.
- Protect user changes and secrets in the working tree.
- Name open questions and follow-up work instead of doing it on the side.
- In the final report, state what was done, which checks ran, which did not
  or failed, and what risks remain.

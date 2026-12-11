"""Tests for the installed MediaMTX Monitor command."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPOSITORY_DIR = Path(__file__).resolve().parents[1]
CLI = REPOSITORY_DIR / "mediamtx-monitor"
UNINSTALLER = REPOSITORY_DIR / "uninstall.sh"
MARKER = ".mediamtx-monitor-install"
SERVICES = (
    "mediamtx-api.service",
    "mediamtx-collector.service",
    "mediamtx-system.service",
)
LEGACY_SERVICE = "mediamtx-systeminfo.service"


class MediaMTXMonitorCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir)
        self.install_dir = self.temp_dir / "installation"
        self.cli_path = self.temp_dir / "installed-bin/mediamtx-monitor"
        self.source_dir = self.temp_dir / "source"
        self.service_dir = self.temp_dir / "systemd"
        self.fake_bin = self.temp_dir / "fake-bin"
        self.log_file = self.temp_dir / "commands.log"
        self.fake_bin.mkdir()
        self.cli_path.parent.mkdir()
        self._write_executable(
            self.fake_bin / "git",
            """#!/usr/bin/env bash
set -euo pipefail
printf 'git %s\n' "$*" >> "$FAKE_LOG"
if [[ "$1" == "-C" && "$3" == "rev-parse" ]]; then
  printf '%s\n' "${FAKE_REVISION:-1111111111111111111111111111111111111111}"
  exit 0
fi
if [[ "$1" == "ls-remote" ]]; then
  [[ -z "${FAKE_LS_REMOTE_ERROR:-}" ]] || exit 128
  # Branches the fake repository has; ls-remote --exit-code returns 2 otherwise.
  [[ " ${FAKE_BRANCHES:-main} " == *" ${@: -1} "* ]] || exit 2
  exit 0
fi
destination="${@: -1}"
cp -a "$FAKE_REPOSITORY" "$destination"
""",
        )
        self._write_executable(
            self.fake_bin / "apt-get",
            """#!/usr/bin/env bash
printf 'apt-get %s\n' "$*" >> "$FAKE_LOG"
# Another package manager holds the list lock for the next N updates.
if [[ " $* " == *" update "* && -n "${FAKE_APT_LOCKED_UPDATES:-}" ]]; then
  left=$(cat "$FAKE_APT_LOCKED_UPDATES")
  if [[ "$left" -gt 0 ]]; then
    printf '%s\n' "$((left - 1))" > "$FAKE_APT_LOCKED_UPDATES"
    printf 'E: Could not get lock /var/lib/apt/lists/lock. It is held by process 4242 (unattended-upgr)\n' >&2
    exit 100
  fi
fi
[[ "${FAIL_APT:-}" != update || " $* " != *" update "* ]] || { printf 'E: Failed to fetch\n' >&2; exit 100; }
[[ "${FAIL_APT:-}" != install || " $* " != *" install "* ]] || exit 100
exit 0
""",
        )
        self._write_executable(
            self.fake_bin / "systemctl",
            """#!/usr/bin/env bash
set -euo pipefail
printf 'systemctl %s\n' "$*" >> "$FAKE_LOG"
if [[ "$1" == "list-unit-files" ]]; then
  legacy_unit="${MEDIAMTX_MONITOR_SERVICE_DIR:?}/$2"
  [[ ! -e "$legacy_unit" && ! -L "$legacy_unit" ]] || printf '%s enabled\n' "$2"
  exit 0
fi
if [[ "$1" == "daemon-reload" && "${FAIL_DAEMON_RELOAD:-}" == "yes" ]]; then
  exit 1
fi
if [[ "$1" == "restart" && "${FAIL_RESTART:-}" == "yes" ]]; then
  exit 1
fi
if [[ "$1" == "disable" && "${FAIL_LEGACY_DISABLE:-}" == "yes" ]]; then
  exit 1
fi
if [[ "$1" == "is-enabled" ]]; then
  if [[ " ${FAKE_DISABLED:-} " == *" $2 "* ]]; then printf 'disabled\n'; exit 1; fi
  printf 'enabled\n'
  exit 0
fi
if [[ "$1" == "is-active" ]]; then
  if [[ " ${FAKE_INACTIVE:-} " == *" $2 "* ]]; then printf 'inactive\n'; exit 3; fi
  # Ein fehlerhafter Dienst fällt erst nach dem Neustart mit der neuen Laufzeit aus.
  if [[ "${FAIL_SERVICE:-}" == "$2" ]] && grep -q '^systemctl restart' "$FAKE_LOG"; then
    printf 'failed\n'
    exit 3
  fi
  printf 'active\n'
fi
""",
        )
        # python3 -m venv ohne Netz: eine venv, deren python jeden Aufruf protokolliert.
        self._write_executable(
            self.fake_bin / "python3",
            """#!/usr/bin/env bash
set -euo pipefail
printf 'python3 %s\n' "$*" >> "$FAKE_LOG"
if [[ "$1" == "-m" && "$2" == "venv" ]]; then
  mkdir -p "$3/bin"
  cat > "$3/bin/python" <<'PYTHON'
#!/usr/bin/env bash
printf '%s %s\n' "$0" "$*" >> "$FAKE_LOG"
[[ "${FAIL_CHECK:-}" != pip || "$*" != "-m pip check" ]] || exit 1
[[ "${FAIL_CHECK:-}" != config || "$*" != *config_check.py* ]] || exit 1
if [[ "$*" == *monitor_status.py* ]]; then
  [[ "${FAIL_CHECK:-}" != status ]] || { printf 'Fehler: Redis nicht erreichbar\n'; exit 1; }
  if [[ -n "${FAIL_STATUS_ONCE:-}" && ! -e "$FAIL_STATUS_ONCE" ]]; then
    touch "$FAIL_STATUS_ONCE"; exit 1
  fi
fi
exit 0
PYTHON
  chmod 0755 "$3/bin/python"
  printf '#!%s/bin/python\n' "$3" > "$3/bin/uvicorn"
  exit 0
fi
exec /usr/bin/python3 "$@"
""",
        )
        self.env = os.environ.copy()
        self.env.update(
            {
                "MEDIAMTX_MONITOR_INSTALL_DIR": str(self.install_dir),
                "MEDIAMTX_MONITOR_CLI_PATH": str(self.cli_path),
                "MEDIAMTX_MONITOR_SERVICE_DIR": str(self.service_dir),
                "MEDIAMTX_MONITOR_REPOSITORY_URL": "https://example.invalid/monitor.git",
                "FAKE_REPOSITORY": str(self.source_dir),
                "FAKE_LOG": str(self.log_file),
                "MEDIAMTX_MONITOR_CHECK_INTERVAL": "0",
                "PATH": f"{self.fake_bin}:{self.env['PATH']}",
            }
        )

    def _write_executable(self, path: Path, content: str) -> None:
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def _create_installation(
        self, version: str = "0.1.0", revision: str | None = None, marker: bool = True
    ) -> None:
        (self.install_dir / "bin").mkdir(parents=True)
        (self.install_dir / "static").mkdir()
        (self.install_dir / "config").mkdir()
        self.service_dir.mkdir()
        (self.install_dir / "venv/bin").mkdir(parents=True)
        (self.install_dir / "VERSION").write_text(f"{version}\n", encoding="utf-8")
        if revision is not None:
            (self.install_dir / "REVISION").write_text(f"{revision}\n", encoding="utf-8")
        (self.install_dir / "bin/old.py").write_text("old\n", encoding="utf-8")
        (self.install_dir / "static/old.js").write_text("old\n", encoding="utf-8")
        (self.install_dir / "config/collector.yaml").write_text("local: true\n", encoding="utf-8")
        (self.temp_dir / "mediamtx.yml").write_text("local mediamtx\n", encoding="utf-8")
        (self.service_dir / "mediamtx.service").write_text(
            "local mediamtx unit\n", encoding="utf-8"
        )
        (self.service_dir / "mediamtx-api.service").write_text(
            "ExecStart=python bin/mediamtx_api.py\n", encoding="utf-8"
        )
        (self.service_dir / "mediamtx-collector.service").write_text(
            "ExecStart=python bin/mediamtx_collector.py\n", encoding="utf-8"
        )
        (self.service_dir / "mediamtx-system.service").write_text(
            "ExecStart=python bin/mediamtx_systeminfo.py\n", encoding="utf-8"
        )
        self._write_executable(
            self.install_dir / "venv/bin/python",
            "#!/usr/bin/env bash\nprintf '%s %s\n' \"$0\" \"$*\" >> \"$FAKE_LOG\"\n"
            "if [[ \"$*\" == *monitor_status.py* && \"${FAIL_CHECK:-}\" == status ]]; then\n"
            "  printf 'Fehler: Redis nicht erreichbar\\n'; exit 1\nfi\n",
        )
        if marker:
            subprocess.run(
                ["bash", str(UNINSTALLER), "--write-marker", str(self.install_dir), "--account-created"],
                env=self.env, check=True,
            )

    def _create_source(self, version: str = "0.1.1") -> None:
        (self.source_dir / "bin").mkdir(parents=True)
        (self.source_dir / "static").mkdir()
        (self.source_dir / "config").mkdir()
        (self.source_dir / "systemd").mkdir()
        (self.source_dir / "VERSION").write_text(f"{version}\n", encoding="utf-8")
        (self.source_dir / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
        (self.source_dir / "bin/new.py").write_text("new\n", encoding="utf-8")
        (self.source_dir / "static/new.js").write_text("new\n", encoding="utf-8")
        (self.source_dir / "config/collector.yaml").write_text("upstream: true\n", encoding="utf-8")
        for service in SERVICES:
            shutil.copy2(REPOSITORY_DIR / "systemd" / service, self.source_dir / "systemd" / service)
        self._write_executable(
            self.source_dir / "mediamtx-monitor",
            "#!/usr/bin/env bash\nprintf 'new cli\n'\n",
        )
        shutil.copy2(UNINSTALLER, self.source_dir / "uninstall.sh")

    def _run(self, *options: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(CLI), *options],
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_version_reads_installed_version(self) -> None:
        self._create_installation("2.3.4")
        result = self._run("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "MediaMTX Monitor 2.3.4\n")

    def test_upgrade_rejects_missing_installation(self) -> None:
        result = self._run("--upgrade")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No existing MediaMTX Monitor installation found", result.stderr)
        self.assertIn("Run install.sh first", result.stderr)

    def test_same_version_stops_without_changes_or_services(self) -> None:
        self._create_installation(revision="1" * 40)
        self._create_source("0.1.0")
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Installed: 0.1.0 (1111111)", result.stdout)
        # An installation without branch records the branch it now follows.
        self.assertIn("already up to date: 0.1.0 (1111111, main)", result.stdout)
        self.assertTrue((self.install_dir / "bin/old.py").exists())
        log = self.log_file.read_text(encoding="utf-8")
        self.assertNotIn("python -m pip install", log)
        self.assertNotIn("systemctl disable", log)
        self.assertNotIn("systemctl daemon-reload", log)
        self.assertNotIn("systemctl restart", log)

    def test_upgrade_updates_program_dependencies_version_and_services(self) -> None:
        self._create_installation()
        self._create_source()
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.install_dir / "bin/new.py").is_file())
        self.assertFalse((self.install_dir / "bin/old.py").exists())
        self.assertTrue((self.install_dir / "static/new.js").is_file())
        self.assertEqual(
            (self.install_dir / "config/collector.yaml").read_text(encoding="utf-8"),
            "local: true\n",
        )
        self.assertEqual((self.install_dir / "VERSION").read_text(encoding="utf-8"), "0.1.1\n")
        log = self.log_file.read_text(encoding="utf-8")
        self.assertRegex(
            log,
            rf"{self.install_dir}\.upgrade-\w+/venv/bin/python -m pip install "
            rf"--disable-pip-version-check -r {self.install_dir}\.upgrade-\w+/requirements.txt",
        )
        self.assertIn("systemctl daemon-reload", log)
        self.assertIn(f"systemctl restart {' '.join(SERVICES)}", log)
        for service in SERVICES:
            self.assertIn(f"systemctl is-active {service}", log)
        self.assertIn("Branch of the installation is unknown; using main.", result.stdout)
        self.assertIn("git clone --depth 1 --branch main", log)
        self.assertIn(
            "Upgrade complete: 0.1.0 (unknown commit) -> 0.1.1 (1111111, main)", result.stdout
        )
        self.assertEqual(
            (self.install_dir / "REVISION").read_text(encoding="utf-8"),
            "1" * 40 + "\nbranch=main\n",
        )

    def test_same_version_with_new_commit_updates(self) -> None:
        self._create_installation("0.1.0", revision="a" * 40)
        self._create_source("0.1.0")
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.install_dir / "bin/new.py").is_file())
        self.assertIn("Upgrade complete: 0.1.0 (aaaaaaa) -> 0.1.0 (1111111, main)", result.stdout)
        self.assertEqual(
            (self.install_dir / "REVISION").read_text(encoding="utf-8"),
            "1" * 40 + "\nbranch=main\n",
        )
        self.assertIn(f"systemctl restart {' '.join(SERVICES)}", self.log_file.read_text())

    def test_unknown_commit_updates_once_then_stops(self) -> None:
        self._create_installation("0.1.0")
        self._create_source("0.1.0")
        first = self._run("--upgrade")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("Installed: 0.1.0 (unknown commit)", first.stdout)
        self.assertIn("Upgrade complete", first.stdout)
        second = self._run("--upgrade")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("already up to date: 0.1.0 (1111111, main)", second.stdout)
        self.assertNotIn("Branch of the installation is unknown", second.stdout)

    def test_invalid_downloaded_commit_aborts_before_changes(self) -> None:
        self._create_installation()
        self._create_source()
        self.env["FAKE_REVISION"] = "not-a-commit"
        result = self._run("--upgrade")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid downloaded commit", result.stderr)
        self.assertTrue((self.install_dir / "bin/old.py").exists())

    def test_version_shows_installed_commit_when_known(self) -> None:
        self._create_installation("2.3.4", revision="0123456789" * 4)
        result = self._run("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "MediaMTX Monitor 2.3.4 (0123456)\n")

    def _write_revision(self, *lines: str) -> None:
        (self.install_dir / "REVISION").write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")

    def test_version_shows_branch_and_local_changes(self) -> None:
        self._create_installation("2.3.4")
        self._write_revision("0123456789" * 4, "branch=feat/x", "dirty=yes")
        result = self._run("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "MediaMTX Monitor 2.3.4 (0123456, feat/x, local changes)\n")

    def test_upgrade_follows_the_recorded_branch(self) -> None:
        self._create_installation("0.1.0")
        self._write_revision("a" * 40, "branch=feat/x")
        self._create_source("0.1.0")
        self.env["FAKE_BRANCHES"] = "main feat/x"
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("using main", result.stdout)
        self.assertIn("git clone --depth 1 --branch feat/x", self.log_file.read_text())
        self.assertIn("-> 0.1.0 (1111111, feat/x)", result.stdout)
        self.assertEqual((self.install_dir / "REVISION").read_text(encoding="utf-8"),
                         "1" * 40 + "\nbranch=feat/x\n")

    def test_removed_branch_returns_to_main_and_says_so(self) -> None:
        self._create_installation("0.1.0")
        self._write_revision("a" * 40, "branch=feat/merged")
        self._create_source("0.1.0")
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Branch feat/merged of the installation is no longer in the repository; "
                      "using main.", result.stdout)
        self.assertIn("git clone --depth 1 --branch main", self.log_file.read_text())

    def test_same_commit_from_main_records_main_once(self) -> None:
        self._create_installation("0.1.0")
        self._write_revision("1" * 40, "branch=feat/merged")
        self._create_source("0.1.0")
        first = self._run("--upgrade")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("no longer in the repository; using main.", first.stdout)
        self.assertIn("already up to date: 0.1.0 (1111111, main)", first.stdout)
        self.assertTrue((self.install_dir / "bin/old.py").exists())
        self.assertEqual((self.install_dir / "REVISION").read_text(encoding="utf-8"),
                         "1" * 40 + "\nbranch=main\n")
        second = self._run("--upgrade")
        self.assertNotIn("using main", second.stdout)

    def test_branch_override_wins_and_is_named(self) -> None:
        self._create_installation("0.1.0")
        self._write_revision("a" * 40, "branch=feat/x")
        self._create_source("0.1.0")
        self.env.update({"FAKE_BRANCHES": "main feat/x", "MEDIAMTX_MONITOR_BRANCH": "main"})
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Using branch main (MEDIAMTX_MONITOR_BRANCH).", result.stdout)
        log = self.log_file.read_text()
        self.assertNotIn("ls-remote", log)
        self.assertIn("git clone --depth 1 --branch main", log)

    def test_unreachable_repository_aborts_before_changes(self) -> None:
        self._create_installation("0.1.0")
        self._write_revision("a" * 40, "branch=main")
        self._create_source("0.1.0")
        self.env["FAKE_LS_REMOTE_ERROR"] = "yes"
        result = self._run("--upgrade")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Repository is not reachable", result.stderr)
        self.assertNotIn("git clone", self.log_file.read_text())
        self.assertTrue((self.install_dir / "bin/old.py").exists())

    def test_local_changes_are_replaced_even_with_the_same_commit(self) -> None:
        # A development deployment with local changes is never "up to date".
        self._create_installation("0.1.0")
        self._write_revision("1" * 40, "branch=main", "dirty=yes")
        self._create_source("0.1.0")
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Installed: 0.1.0 (1111111, main, local changes)", result.stdout)
        self.assertNotIn("already up to date", result.stdout)
        self.assertTrue((self.install_dir / "bin/new.py").is_file())
        self.assertEqual((self.install_dir / "REVISION").read_text(encoding="utf-8"),
                         "1" * 40 + "\nbranch=main\n")
        again = self._run("--upgrade")
        self.assertIn("already up to date: 0.1.0 (1111111, main)", again.stdout)

    def test_upgrade_removes_active_legacy_system_monitor(self) -> None:
        self._create_installation()
        self._create_source()
        legacy_unit = self.service_dir / LEGACY_SERVICE
        legacy_file = self.install_dir / "bin/mediamtx_systeminfo.py"
        legacy_unit.write_text("legacy unit\n", encoding="utf-8")
        legacy_file.write_text("legacy writer\n", encoding="utf-8")

        result = self._run("--upgrade")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(legacy_unit.exists())
        self.assertFalse(legacy_file.exists())
        self.assertFalse((self.install_dir / "bin/old.py").exists())
        self.assertIn(f"Removing legacy service {LEGACY_SERVICE}", result.stdout)
        self.assertIn("Removing legacy file bin/mediamtx_systeminfo.py", result.stdout)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn(f"systemctl disable --now {LEGACY_SERVICE}", log)
        self.assertLess(
            log.index(f"systemctl disable --now {LEGACY_SERVICE}"),
            log.index("systemctl daemon-reload"),
        )
        self.assertIn(f"systemctl restart {' '.join(SERVICES)}", log)
        for service in SERVICES:
            self.assertTrue((self.service_dir / service).is_file())

    def test_upgrade_without_legacy_artifacts_is_quiet_and_idempotent(self) -> None:
        self._create_installation()
        self._create_source()

        first_result = self._run("--upgrade")
        second_result = self._run("--upgrade")

        self.assertEqual(first_result.returncode, 0, first_result.stderr)
        self.assertEqual(second_result.returncode, 0, second_result.stderr)
        self.assertNotIn("Removing legacy", first_result.stdout)
        self.assertNotIn("Removing legacy", second_result.stdout)
        self.assertFalse((self.install_dir / "bin/old.py").exists())

    def test_upgrade_removes_legacy_file_when_service_is_absent(self) -> None:
        self._create_installation()
        self._create_source()
        legacy_file = self.install_dir / "bin/mediamtx_systeminfo.py"
        legacy_file.write_text("legacy writer\n", encoding="utf-8")

        result = self._run("--upgrade")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(legacy_file.exists())
        log = self.log_file.read_text(encoding="utf-8")
        self.assertNotIn(f"systemctl disable --now {LEGACY_SERVICE}", log)

    def test_inactive_disabled_legacy_service_cleanup_is_idempotent(self) -> None:
        self._create_installation()
        self._create_source()
        legacy_unit = self.service_dir / LEGACY_SERVICE
        legacy_unit.write_text("legacy unit\n", encoding="utf-8")

        first_result = self._run("--upgrade")
        legacy_unit.write_text("legacy unit returned\n", encoding="utf-8")
        second_result = self._run("--upgrade")

        self.assertEqual(first_result.returncode, 0, first_result.stderr)
        self.assertEqual(second_result.returncode, 0, second_result.stderr)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertEqual(log.count(f"systemctl disable --now {LEGACY_SERVICE}\n"), 2)
        self.assertEqual(log.count("systemctl daemon-reload\n"), 2)

    def test_legacy_service_disable_failure_aborts_before_application_update(self) -> None:
        self._create_installation()
        self._create_source()
        (self.service_dir / LEGACY_SERVICE).write_text("legacy unit\n", encoding="utf-8")
        self.env["FAIL_LEGACY_DISABLE"] = "yes"

        result = self._run("--upgrade")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Failed to stop and disable legacy service", result.stderr)
        self.assertFalse((self.install_dir / "bin/new.py").exists())
        self.assertNotIn("Upgrade complete", result.stdout)

    def test_upgrade_migrates_monitor_units_without_touching_local_configuration(self) -> None:
        self._create_installation()
        self._create_source()
        collector_config = self.install_dir / "config/collector.yaml"
        mediamtx_config = self.temp_dir / "mediamtx.yml"
        mediamtx_unit = self.service_dir / "mediamtx.service"

        result = self._run("--upgrade")

        self.assertEqual(result.returncode, 0, result.stderr)
        for service in SERVICES:
            self.assertEqual(
                (self.service_dir / service).read_bytes(),
                (self.source_dir / "systemd" / service).read_bytes(),
            )
        self.assertIn(
            "bin/monitoring_api.py",
            (self.service_dir / "mediamtx-api.service").read_text(encoding="utf-8"),
        )
        self.assertIn(
            "bin/system_monitor.py",
            (self.service_dir / "mediamtx-system.service").read_text(encoding="utf-8"),
        )
        self.assertEqual(mediamtx_unit.read_text(encoding="utf-8"), "local mediamtx unit\n")
        self.assertEqual(collector_config.read_text(encoding="utf-8"), "local: true\n")
        self.assertEqual(mediamtx_config.read_text(encoding="utf-8"), "local mediamtx\n")
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn("systemctl daemon-reload", log)
        self.assertIn(f"systemctl restart {' '.join(SERVICES)}", log)

    def test_daemon_reload_failure_does_not_report_success(self) -> None:
        self._create_installation()
        self._create_source()
        self.env["FAIL_DAEMON_RELOAD"] = "yes"

        result = self._run("--upgrade")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Failed to reload systemd units", result.stderr)
        self.assertNotIn("Upgrade complete", result.stdout)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn("systemctl daemon-reload", log)
        self.assertNotIn("systemctl restart", log)

    def test_upgrade_replaces_installed_cli_and_keeps_it_executable(self) -> None:
        self._create_installation()
        self._create_source()
        self._write_executable(
            self.cli_path,
            "#!/usr/bin/env bash\nprintf 'old cli\n'\n",
        )

        result = self._run("--upgrade")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cli_path.read_bytes(), (self.source_dir / "mediamtx-monitor").read_bytes())
        self.assertTrue(os.access(self.cli_path, os.X_OK))

    def test_service_failure_does_not_report_success(self) -> None:
        self._create_installation()
        self._create_source()
        self.env["FAIL_SERVICE"] = "mediamtx-collector.service"
        result = self._run("--upgrade")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Service is not active", result.stderr)
        self.assertNotIn("Upgrade complete", result.stdout)

    def test_restart_failure_does_not_report_success(self) -> None:
        self._create_installation()
        self._create_source()
        self.env["FAIL_RESTART"] = "yes"

        result = self._run("--upgrade")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Failed to restart monitor services", result.stderr)
        self.assertNotIn("Upgrade complete", result.stdout)

    def _siblings(self) -> list[str]:
        return sorted(p.name for p in self.temp_dir.iterdir() if p.name.startswith("installation."))

    def test_new_runtime_is_built_and_checked_beside_the_installation(self) -> None:
        self._create_installation(revision="a" * 40)
        self._create_source()
        (self.install_dir / ".cache").mkdir()
        (self.install_dir / ".cache/pip-marker").write_text("cache\n", encoding="utf-8")
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertRegex(log, rf"python3 -m venv {self.install_dir}\.upgrade-\w+/venv")
        self.assertRegex(log, r"\.upgrade-\w+/venv/bin/python -m pip check")
        self.assertRegex(log, rf"config_check\.py --standard {self.install_dir}/config/collector.yaml")
        # Prüfungen vor dem Austausch, Austausch vor dem Neustart.
        self.assertLess(log.index("config_check.py"), log.index("systemctl daemon-reload"))
        self.assertEqual(
            (self.install_dir / "venv/bin/uvicorn").read_text(encoding="utf-8"),
            f"#!{self.install_dir}/venv/bin/python\n",
        )
        self.assertEqual((self.install_dir / ".cache/pip-marker").read_text(encoding="utf-8"), "cache\n")
        self.assertEqual((self.install_dir / "config/collector.yaml").read_text(encoding="utf-8"), "local: true\n")
        self.assertEqual(self._siblings(), [])
        self.assertNotIn("mediamtx.service", log)
        # Redis appears only as a package of the maintenance (#40), never as a service.
        redis_lines = [line for line in log.splitlines() if "redis" in line]
        self.assertEqual(len(redis_lines), 1, redis_lines)
        self.assertTrue(redis_lines[0].startswith("apt-get install -q -y --only-upgrade"))

    def _assert_previous_runtime(self) -> None:
        self.assertTrue((self.install_dir / "bin/old.py").exists())
        self.assertFalse((self.install_dir / "bin/new.py").exists())
        self.assertEqual((self.install_dir / "VERSION").read_text(encoding="utf-8"), "0.1.0\n")
        self.assertEqual((self.install_dir / "REVISION").read_text(encoding="utf-8"), "a" * 40 + "\n")
        self.assertEqual((self.install_dir / "config/collector.yaml").read_text(encoding="utf-8"), "local: true\n")
        self.assertEqual(
            (self.service_dir / "mediamtx-api.service").read_text(encoding="utf-8"),
            "ExecStart=python bin/mediamtx_api.py\n",
        )
        self.assertEqual((self.service_dir / "mediamtx.service").read_text(encoding="utf-8"), "local mediamtx unit\n")
        self.assertEqual(self.cli_path.read_text(encoding="utf-8"), "#!/usr/bin/env bash\nprintf 'old cli\n'\n")
        self.assertEqual(self._siblings(), [])

    def test_failure_after_swap_restores_the_previous_runtime(self) -> None:
        self._create_installation(revision="a" * 40)
        self._create_source()
        self._write_executable(self.cli_path, "#!/usr/bin/env bash\nprintf 'old cli\n'\n")
        self.env["MEDIAMTX_MONITOR_TEST_FAIL_AFTER_SWAP"] = "1"
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Rollback: restoring the previous runtime", result.stderr)
        self._assert_previous_runtime()
        log = self.log_file.read_text(encoding="utf-8")
        # Die Dienste liefen nie mit der neuen Laufzeit: kein Neustart nötig.
        self.assertNotIn("systemctl restart", log)
        self.assertEqual(log.count("systemctl daemon-reload"), 2)

    def test_service_failing_after_restart_rolls_back_and_restarts_previous_services(self) -> None:
        self._create_installation(revision="a" * 40)
        self._create_source()
        self._write_executable(self.cli_path, "#!/usr/bin/env bash\nprintf 'old cli\n'\n")
        self.env["FAIL_SERVICE"] = "mediamtx-collector.service"
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Service is not active after upgrade: mediamtx-collector.service", result.stderr)
        self._assert_previous_runtime()
        log = self.log_file.read_text(encoding="utf-8")
        self.assertEqual(log.count(f"systemctl restart {' '.join(SERVICES)}\n"), 2)

    def test_mixed_service_states_are_kept(self) -> None:
        self._create_installation(revision="a" * 40)
        self._create_source()
        self.env["FAKE_INACTIVE"] = "mediamtx-system.service"
        self.env["FAKE_DISABLED"] = "mediamtx-system.service"
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mediamtx-system.service      inactive, disabled", result.stdout)
        self.assertIn("mediamtx-system      not started (was not active)", result.stdout)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn("systemctl restart mediamtx-api.service mediamtx-collector.service\n", log)
        for action in ("enable", "disable", "start ", "stop"):
            self.assertNotIn(f"systemctl {action}", log)

    def test_mixed_states_rollback_restarts_only_previously_active_services(self) -> None:
        self._create_installation(revision="a" * 40)
        self._create_source()
        self.env["FAKE_INACTIVE"] = "mediamtx-system.service"
        self.env["FAIL_SERVICE"] = "mediamtx-api.service"
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 1)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertEqual(log.count("systemctl restart mediamtx-api.service mediamtx-collector.service\n"), 2)
        self.assertNotIn("mediamtx-system.service\n", log.split("systemctl restart", 1)[1].split("\n")[0])

    def test_failed_checks_leave_the_installation_untouched(self) -> None:
        for check in ("pip", "config"):
            with self.subTest(check=check):
                shutil.rmtree(self.install_dir, ignore_errors=True)
                shutil.rmtree(self.service_dir, ignore_errors=True)
                shutil.rmtree(self.source_dir, ignore_errors=True)
                self.log_file.unlink(missing_ok=True)
                self._create_installation(revision="a" * 40)
                self._create_source()
                self.env["FAIL_CHECK"] = check
                result = self._run("--upgrade")
                self.assertEqual(result.returncode, 1)
                self.assertTrue((self.install_dir / "bin/old.py").exists())
                self.assertEqual(self._siblings(), [])
                log = self.log_file.read_text(encoding="utf-8")
                self.assertNotIn("systemctl daemon-reload", log)
                self.assertNotIn("systemctl restart", log)
        self.env.pop("FAIL_CHECK")

    def test_upgrade_installs_uninstaller_and_lists_only_new_files(self) -> None:
        self._create_installation()
        self._create_source()
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        uninstaller = self.install_dir / "uninstall.sh"
        self.assertEqual(uninstaller.read_bytes(), UNINSTALLER.read_bytes())
        self.assertTrue(os.access(uninstaller, os.X_OK))
        marker = (self.install_dir / MARKER).read_text(encoding="utf-8").splitlines()
        self.assertEqual(marker[0], "mediamtx-monitor-install 1")
        # The account record of the installer survives the upgrade.
        self.assertIn("account mediamtxmon", marker)
        for entry in ("dir bin", "file bin/new.py", "file static/new.js", "file uninstall.sh",
                      "file VERSION", "file REVISION", "file venv/bin/python"):
            self.assertIn(entry, marker)
        self.assertNotIn("file bin/old.py", marker)
        self.assertFalse(any(line.endswith("collector.yaml") and not line.startswith("config ")
                             for line in marker))

    def test_installation_without_marker_is_updated_once(self) -> None:
        self._create_installation("0.1.0", revision="1" * 40 + "\nbranch=main", marker=False)
        self._create_source("0.1.0")
        first = self._run("--upgrade")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("Installation marker missing; this upgrade adds the uninstaller.", first.stdout)
        self.assertIn("Upgrade complete", first.stdout)
        marker = (self.install_dir / MARKER).read_text(encoding="utf-8").splitlines()
        # Who created the account of an older installation is unknown.
        self.assertFalse(any(line.startswith("account ") for line in marker))
        self.assertTrue((self.install_dir / "uninstall.sh").is_file())
        second = self._run("--upgrade")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("already up to date", second.stdout)
        self.assertNotIn("marker missing", second.stdout)

    def test_failed_upgrade_without_marker_leaves_no_marker(self) -> None:
        self._create_installation(marker=False)
        self._create_source()
        self.env["MEDIAMTX_MONITOR_TEST_FAIL_AFTER_SWAP"] = "1"
        result = self._run("--upgrade")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.install_dir / MARKER).exists())
        self.assertFalse((self.install_dir / "uninstall.sh").exists())
        self.assertTrue((self.install_dir / "bin/old.py").exists())

    def test_uninstall_runs_the_installed_uninstaller_with_its_options(self) -> None:
        self._create_installation()
        self._write_executable(
            self.install_dir / "uninstall.sh",
            "#!/usr/bin/env bash\nprintf 'uninstaller %s\\n' \"$*\" >> \"$FAKE_LOG\"\n",
        )
        result = self._run("--uninstall", "--purge", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("uninstaller --purge --yes", self.log_file.read_text(encoding="utf-8"))

    def test_uninstall_refuses_a_missing_or_writable_uninstaller(self) -> None:
        self._create_installation()
        missing = self._run("--uninstall")
        self.assertEqual(missing.returncode, 1)
        self.assertIn("Run sudo mediamtx-monitor --upgrade once", missing.stderr)
        self._write_executable(
            self.install_dir / "uninstall.sh",
            "#!/usr/bin/env bash\nprintf 'uninstaller\\n' >> \"$FAKE_LOG\"\n",
        )
        (self.install_dir / "uninstall.sh").chmod(0o777)
        writable = self._run("--uninstall", "--yes")
        self.assertEqual(writable.returncode, 1)
        self.assertIn("writable by others; not executed", writable.stderr)
        self.assertFalse(self.log_file.exists() and "uninstaller" in self.log_file.read_text())

    def test_help_lists_all_options(self) -> None:
        for option in ("--help", "-h"):
            result = self._run(option)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in ("--version", "--status", "--check [FILE]", "--check-config",
                         "--upgrade", "--uninstall", "--purge", "--yes"):
                self.assertIn(name, result.stdout)

    def test_unchanged_monitor_still_maintains_packages_and_checks_operation(self) -> None:
        self._create_installation(revision="1" * 40 + "\nbranch=main")
        self._create_source("0.1.0")
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        self.assertIn("Monitor program unchanged.", out)
        self.assertIn("Package maintenance: redis-server python3 python3-venv ffmpeg rsync "
                      "ca-certificates (installed ones only, upgrades only).", out)
        self.assertIn("an update of redis-server restarts Redis", out)
        # Notice, maintenance, check, then the success message.
        self.assertLess(out.index("Package maintenance"), out.index("Checking operation"))
        self.assertLess(out.index("Redis reachable, monitor services working."),
                        out.index("already up to date"))
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn("apt-get -qq --error-on=any update", log)
        self.assertIn(
            "apt-get install -q -y --only-upgrade --no-install-recommends "
            "-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold "
            "-o DPkg::Lock::Timeout=600 "
            "redis-server python3 python3-venv ffmpeg rsync ca-certificates", log)
        self.assertNotIn("Waiting up to", out)
        self.assertLess(log.index("apt-get install"), log.index("monitor_status.py"))
        # Nothing is restarted or newly installed by the monitor itself.
        self.assertNotIn("systemctl restart", log)
        self.assertNotRegex(log, r"apt-get (?!-qq --error-on=any update)(?!install -q -y --only-upgrade)")

    def test_maintained_packages_are_installed_by_the_installer(self) -> None:
        installer = (REPOSITORY_DIR / "install.sh").read_text(encoding="utf-8")
        cli = CLI.read_text(encoding="utf-8")
        packages = cli.split("readonly MAINTAINED_PACKAGES=(", 1)[1].split(")", 1)[0].split()
        apt_install = installer.split("apt-get install", 1)[1].split("\n\n", 1)[0]
        for package in packages:
            self.assertIn(f"  {package} \\", apt_install + " \\", package)
        self.assertIn("-o Dpkg::Options::=--force-confold", apt_install)

    def test_package_errors_give_no_success_message(self) -> None:
        for failing, version in (("update", "0.1.0"), ("install", "0.1.0"), ("install", "0.1.1")):
            with self.subTest(failing=failing, version=version):
                shutil.rmtree(self.temp_dir / "installation", ignore_errors=True)
                shutil.rmtree(self.service_dir, ignore_errors=True)
                shutil.rmtree(self.source_dir, ignore_errors=True)
                self._create_installation(revision="1" * 40 + "\nbranch=main")
                self._create_source(version)
                self.env["FAIL_APT"] = failing
                result = self._run("--upgrade")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"Package maintenance failed: apt-get {failing}", result.stderr)
                self.assertNotIn("already up to date", result.stdout)
                self.assertNotIn("Upgrade complete", result.stdout)
                if version == "0.1.1":
                    # The monitor update itself stays; packages are a separate step.
                    self.assertIn("Monitor program updated.", result.stdout)
                    self.assertTrue((self.install_dir / "bin/new.py").is_file())

    def test_package_maintenance_waits_while_another_package_manager_holds_the_lock(self) -> None:
        """unattended-upgrades after boot must not make the upgrade fail."""
        self._create_installation(revision="1" * 40 + "\nbranch=main")
        self._create_source("0.1.0")
        locked = self.temp_dir / "locked-updates"
        locked.write_text("2\n", encoding="utf-8")
        self.env["FAKE_APT_LOCKED_UPDATES"] = str(locked)
        self.env["MEDIAMTX_MONITOR_APT_LOCK_INTERVAL"] = "0"
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("Waiting up to 600 s for another package manager"), 1)
        self.assertIn("already up to date", result.stdout)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertEqual(log.count("apt-get -qq --error-on=any update"), 3)
        self.assertEqual(log.count("apt-get install"), 1)

    def test_package_maintenance_gives_up_on_a_lock_after_the_timeout(self) -> None:
        self._create_installation(revision="1" * 40 + "\nbranch=main")
        self._create_source("0.1.0")
        locked = self.temp_dir / "locked-updates"
        locked.write_text("1000\n", encoding="utf-8")
        self.env["FAKE_APT_LOCKED_UPDATES"] = str(locked)
        self.env["MEDIAMTX_MONITOR_APT_LOCK_TIMEOUT"] = "0"
        result = self._run("--upgrade")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Could not get lock /var/lib/apt/lists/lock", result.stderr)
        self.assertIn("Package maintenance failed: apt-get update", result.stderr)
        self.assertNotIn("already up to date", result.stdout)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertEqual(log.count("apt-get -qq --error-on=any update"), 1)
        self.assertNotIn("apt-get install", log)

    def test_other_apt_update_errors_are_not_retried(self) -> None:
        """An unreachable package source fails at once, even with time left to wait."""
        self._create_installation(revision="1" * 40 + "\nbranch=main")
        self._create_source("0.1.0")
        self.env["FAIL_APT"] = "update"
        self.env["MEDIAMTX_MONITOR_APT_LOCK_INTERVAL"] = "0"
        result = self._run("--upgrade")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("E: Failed to fetch", result.stderr)
        self.assertNotIn("Waiting up to", result.stdout)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertEqual(log.count("apt-get -qq --error-on=any update"), 1)

    def test_failed_operation_check_gives_no_success_message(self) -> None:
        self._create_installation(revision="1" * 40 + "\nbranch=main")
        self._create_source("0.1.0")
        self.env["FAIL_CHECK"] = "status"
        result = self._run("--upgrade")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Check after the upgrade failed (mediamtx-monitor --status exit 1)", result.stderr)
        self.assertIn("Fehler: Redis nicht erreichbar", result.stderr)
        self.assertNotIn("already up to date", result.stdout)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertEqual(log.count("monitor_status.py"), 10)

    def test_operation_check_waits_for_reconnecting_services(self) -> None:
        self._create_installation()
        self._create_source()
        self.env["FAIL_STATUS_ONCE"] = str(self.temp_dir / "status-failed-once")
        result = self._run("--upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Upgrade complete", result.stdout)
        self.assertEqual(self.log_file.read_text(encoding="utf-8").count("monitor_status.py"), 2)

    def test_unknown_option_shows_usage(self) -> None:
        result = self._run("--unknown")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Unknown option", result.stderr)
        self.assertIn("Usage:", result.stderr)


if __name__ == "__main__":
    unittest.main()

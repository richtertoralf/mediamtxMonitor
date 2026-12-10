"""Tests for the controlled development deployment script."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest


REPOSITORY_DIR = Path(__file__).resolve().parents[1]
MONITOR_UNITS = (
    "mediamtx-api.service",
    "mediamtx-collector.service",
    "mediamtx-system.service",
)


class DeployDevTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir)
        self.install_dir = self.temp_dir / "installation"
        self.service_dir = self.temp_dir / "systemd"
        self.fake_bin = self.temp_dir / "fake-bin"
        self.command_log = self.temp_dir / "commands.log"
        self.fake_bin.mkdir()
        self.service_dir.mkdir()
        self._create_checkout()
        self._copy_deployable_application()
        for unit in MONITOR_UNITS:
            shutil.copy2(REPOSITORY_DIR / "systemd" / unit, self.service_dir / unit)
        (self.service_dir / "mediamtx.service").write_text(
            "local MediaMTX unit\n", encoding="utf-8"
        )
        self._write_executable(
            self.fake_bin / "sudo",
            "#!/usr/bin/env bash\nset -euo pipefail\nexec \"$@\"\n",
        )
        # Without root, install cannot hand files to the service account.
        self._write_executable(
            self.fake_bin / "install",
            """#!/usr/bin/env bash
set -euo pipefail
arguments=()
while [[ $# -gt 0 ]]; do
  case "$1" in -o|-g) shift 2 ;; *) arguments+=("$1"); shift ;; esac
done
exec /usr/bin/install "${arguments[@]}"
""",
        )
        self._write_executable(
            self.fake_bin / "systemctl",
            """#!/usr/bin/env bash
set -euo pipefail
printf 'systemctl %s\n' "$*" >> "$FAKE_LOG"
[[ "$1" != "is-active" ]] || printf 'active\n'
""",
        )
        self.env = os.environ.copy()
        self.env.update(
            {
                "FAKE_LOG": str(self.command_log),
                "MEDIAMTX_MONITOR_INSTALL_DIR": str(self.install_dir),
                "MEDIAMTX_MONITOR_SERVICE_DIR": str(self.service_dir),
                "PATH": f"{self.fake_bin}:{self.env['PATH']}",
            }
        )

    def _git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.checkout), "-c", "user.name=Test",
             "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false", *arguments],
            text=True, capture_output=True, check=True,
        ).stdout.strip()

    def _create_checkout(self) -> None:
        """A committed copy of the deployable files, so git state is controlled."""
        self.checkout = self.temp_dir / "checkout"
        for name in ("bin", "static", "config", "systemd", "devtools"):
            shutil.copytree(REPOSITORY_DIR / name, self.checkout / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(REPOSITORY_DIR / "VERSION", self.checkout / "VERSION")
        self._git("init", "-q", "-b", "main")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "test")
        self.deploy_script = self.checkout / "devtools/deploy-dev.sh"

    def _copy_deployable_application(self) -> None:
        shutil.copytree(self.checkout / "bin", self.install_dir / "bin")
        shutil.copytree(self.checkout / "static", self.install_dir / "static")
        (self.install_dir / "config").mkdir()
        shutil.copy2(
            self.checkout / "config/collector.yaml",
            self.install_dir / "config/collector.yaml",
        )
        shutil.copy2(self.checkout / "VERSION", self.install_dir / "VERSION")
        (self.install_dir / "REVISION").write_text(
            f"{self._git('rev-parse', 'HEAD')}\nbranch=main\n", encoding="utf-8"
        )

    def _write_executable(self, path: Path, content: str) -> None:
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def _run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.deploy_script), *arguments],
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_unchanged_units_do_not_trigger_deployment(self) -> None:
        result = self._run("--dry-run")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Keine deploybaren Änderungen gefunden.", result.stdout)
        self.assertNotIn("--- systemd/", result.stdout)
        self.assertFalse(self.command_log.exists())

    def test_dry_run_reports_changed_unit_without_modifying_local_files(self) -> None:
        api_unit = self.service_dir / "mediamtx-api.service"
        api_unit.write_text("ExecStart=python bin/mediamtx_api.py\n", encoding="utf-8")
        original_api_unit = api_unit.read_bytes()
        mediamtx_unit = self.service_dir / "mediamtx.service"
        original_mediamtx_unit = mediamtx_unit.read_bytes()
        collector_config = self.install_dir / "config/collector.yaml"
        original_collector_config = collector_config.read_bytes()

        result = self._run("--dry-run")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--- systemd/", result.stdout)
        self.assertIn("mediamtx-api.service", result.stdout)
        self.assertNotIn("mediamtx-collector.service\n", result.stdout)
        self.assertNotIn("mediamtx-system.service\n", result.stdout)
        self.assertIn("Dry-Run: Es wurden keine Dateien verändert.", result.stdout)
        self.assertEqual(api_unit.read_bytes(), original_api_unit)
        self.assertEqual(mediamtx_unit.read_bytes(), original_mediamtx_unit)
        self.assertEqual(collector_config.read_bytes(), original_collector_config)
        self.assertFalse(self.command_log.exists())

    def test_deployment_installs_changed_unit_reloads_and_restarts(self) -> None:
        api_unit = self.service_dir / "mediamtx-api.service"
        api_unit.write_text("ExecStart=python bin/mediamtx_api.py\n", encoding="utf-8")
        mediamtx_unit = self.service_dir / "mediamtx.service"
        original_mediamtx_unit = mediamtx_unit.read_bytes()
        collector_config = self.install_dir / "config/collector.yaml"
        original_collector_config = collector_config.read_bytes()

        result = self._run()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            api_unit.read_bytes(),
            (self.checkout / "systemd/mediamtx-api.service").read_bytes(),
        )
        self.assertEqual(stat.S_IMODE(api_unit.stat().st_mode), 0o644)
        self.assertEqual(mediamtx_unit.read_bytes(), original_mediamtx_unit)
        self.assertEqual(collector_config.read_bytes(), original_collector_config)
        log = self.command_log.read_text(encoding="utf-8")
        self.assertEqual(log.count("systemctl daemon-reload\n"), 1)
        self.assertIn(
            "systemctl restart mediamtx-api mediamtx-collector mediamtx-system",
            log,
        )
        self.assertNotIn("mediamtx.service", log)
        self.assertIn("Dev-Deployment abgeschlossen.", result.stdout)


    # REVISION (#30)

    def test_local_changes_are_recorded_in_revision(self) -> None:
        (self.checkout / "notes.txt").write_text("lokal\n", encoding="utf-8")
        commit = self._git("rev-parse", "HEAD")

        dry = self._run("--dry-run")
        self.assertIn("--- REVISION", dry.stdout)
        self.assertIn("dirty=yes", dry.stdout)
        self.assertEqual((self.install_dir / "REVISION").read_text(encoding="utf-8"),
                         f"{commit}\nbranch=main\n")

        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.install_dir / "REVISION").read_text(encoding="utf-8"),
                         f"{commit}\nbranch=main\ndirty=yes\n")
        # REVISION alone needs no service restart.
        self.assertNotIn("systemctl restart", self.command_log.read_text(encoding="utf-8")
                         if self.command_log.exists() else "")

    def test_new_commit_updates_revision_with_identical_files(self) -> None:
        (self.checkout / "notes.txt").write_text("lokal\n", encoding="utf-8")
        self._git("add", "notes.txt")
        self._git("commit", "-q", "-m", "notes")
        self._git("switch", "-q", "-c", "feat/x")

        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.install_dir / "REVISION").read_text(encoding="utf-8"),
                         f"{self._git('rev-parse', 'HEAD')}\nbranch=feat/x\n")
        self.assertIn("Keine deploybaren Änderungen gefunden.", self._run("--dry-run").stdout)

    def test_detached_checkout_has_no_branch(self) -> None:
        self._git("switch", "-q", "--detach")
        self._run()
        self.assertEqual((self.install_dir / "REVISION").read_text(encoding="utf-8"),
                         f"{self._git('rev-parse', 'HEAD')}\n")

    # collector.yaml belongs to the operator

    def test_differing_collector_config_is_kept_and_shown(self) -> None:
        config = self.install_dir / "config/collector.yaml"
        config.write_text(config.read_text(encoding="utf-8").replace(
            "api_base_url:", "api_base_url: http://192.0.2.10:9997\n# alt:", 1), encoding="utf-8")
        original = config.read_bytes()

        for arguments in (("--dry-run",), ()):
            result = self._run(*arguments)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--- config/collector.yaml (nur Hinweis, wird nicht übernommen)", result.stdout)
            self.assertIn("-api_base_url: http://192.0.2.10:9997", result.stdout)
            self.assertIn("Keine deploybaren Änderungen gefunden.", result.stdout)
            self.assertEqual(config.read_bytes(), original)
        self.assertFalse(self.command_log.exists())

    def test_missing_collector_config_is_created_from_the_template(self) -> None:
        config = self.install_dir / "config/collector.yaml"
        config.unlink()

        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(config.read_bytes(), (self.checkout / "config/collector.yaml").read_bytes())
        self.assertIn("systemctl restart mediamtx-api mediamtx-collector mediamtx-system",
                      self.command_log.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

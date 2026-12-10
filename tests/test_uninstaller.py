"""Uninstaller: deletes only the monitor's own resources (executing tests).

Every test builds an installation in a temporary directory; systemctl,
getent, userdel and groupdel are fakes that only log. The service account is
the current user, so ownership checks work without root.
"""

from __future__ import annotations

import getpass
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
UNINSTALLER = ROOT / "uninstall.sh"
MARKER = ".mediamtx-monitor-install"
SERVICES = ("mediamtx-api.service", "mediamtx-collector.service", "mediamtx-system.service")


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def snapshot(root: Path) -> dict:
    """All entries below root with type and content; symlinks are not followed."""
    entries = {}
    for directory, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            path = Path(directory, name)
            relative = str(path.relative_to(root))
            if path.is_symlink():
                entries[relative] = ("link", os.readlink(path))
            elif path.is_dir():
                entries[relative] = ("dir", None)
            else:
                entries[relative] = ("file", path.read_bytes())
    return entries


class UninstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.user = getpass.getuser()
        self.install = self.root / "opt/mediamtx-monitoring-backend"
        self.units = self.root / "etc/systemd/system"
        self.cli = self.root / "usr/local/bin/mediamtx-monitor"
        self.data = self.root / "data"
        self.outside = self.root / "outside"
        self.log = self.root / "commands.log"
        fake_bin = self.root / "fake-bin"
        for name, body in {
            "systemctl": 'printf "systemctl %s\\n" "$*" >> "$FAKE_LOG"',
            "userdel": 'printf "userdel %s\\n" "$*" >> "$FAKE_LOG"',
            "groupdel": 'printf "groupdel %s\\n" "$*" >> "$FAKE_LOG"',
            "getent": (
                '[ "$2" = "$FAKE_ACCOUNT" ] || exit 2\n'
                'if [ "$1" = passwd ]; then printf "%s:x:999:999::/opt:/usr/sbin/nologin\\n" "$2"; '
                'else printf "%s:x:999:%s\\n" "$2" "${FAKE_GROUP_MEMBERS:-}"; fi'
            ),
        }.items():
            write(fake_bin / name, f"#!/usr/bin/env bash\n{body}\n").chmod(0o755)
        self.env = dict(
            os.environ,
            PATH=f"{fake_bin}:{os.environ['PATH']}",
            FAKE_LOG=str(self.log),
            FAKE_ACCOUNT=self.user,
            MEDIAMTX_MONITOR_INSTALL_DIR=str(self.install),
            MEDIAMTX_MONITOR_CLI_PATH=str(self.cli),
            MEDIAMTX_MONITOR_SERVICE_DIR=str(self.units),
            MEDIAMTX_MONITOR_SERVICE_USER=self.user,
        )
        self.create_installation()

    def create_installation(self, account_created: bool = True) -> None:
        install = self.install
        for name in ("monitoring_api.py", "mediamtx_collector.py"):
            write(install / "bin" / name, "# program\n")
        write(install / "static/index.html", "<html></html>\n")
        write(install / "static/js/main.js", "// js\n")
        write(install / "venv/pyvenv.cfg", "home = /usr/bin\n")
        write(install / "venv/lib/python3/site-packages/pkg/__init__.py", "")
        write(install / "venv/lib/python3/site-packages/pkg/__pycache__/__init__.cpython-312.pyc", "pyc")
        write(self.outside / "python3", "interpreter outside the installation\n")
        (install / "venv/bin").mkdir(parents=True)
        (install / "venv/bin/python").symlink_to(self.outside / "python3")
        for name in ("requirements.txt", "VERSION", "REVISION"):
            write(install / name, "x\n")
        shutil.copy2(UNINSTALLER, install / "uninstall.sh")
        self.config_text = (
            "collector:\n"
            f'  output_json_path: "{self.data}/streams.json"\n'
            "system_monitor:\n"
            f"  output_json_path: {self.data}/system.json  # copy\n"
        )
        write(install / "config/collector.yaml", self.config_text)
        args = ["--account-created"] if account_created else []
        self.uninstall("--write-marker", str(install), *args, check=True)
        # Created later by the running programs, not listed in the marker.
        write(install / "bin/__pycache__/monitoring_api.cpython-312.pyc", "pyc")
        write(install / ".cache/pip/http/cache-entry", "cache")
        write(self.data / "streams.json", "{}")
        write(self.data / "system.json", "{}")
        self.units.mkdir(parents=True, exist_ok=True)
        for service in SERVICES:
            shutil.copy2(ROOT / "systemd" / service, self.units / service)
        shutil.copy2(ROOT / "mediamtx-monitor", write(self.cli, ""))
        # Shared infrastructure that must stay untouched.
        write(self.units / "mediamtx.service", "[Service]\nExecStart=/usr/local/bin/mediamtx\n")
        write(self.root / "usr/local/bin/mediamtx", "binary\n")
        write(self.root / "usr/local/etc/mediamtx.yml", "paths: {}\n")

    def uninstall(self, *args: str, stdin: str = "", check: bool = False) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(UNINSTALLER), *args], env=self.env, input=stdin,
            capture_output=True, text=True, check=check,
        )

    def commands(self) -> str:
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""

    def assert_shared_infrastructure_untouched(self) -> None:
        self.assertEqual((self.units / "mediamtx.service").read_text(),
                         "[Service]\nExecStart=/usr/local/bin/mediamtx\n")
        self.assertTrue((self.root / "usr/local/bin/mediamtx").is_file())
        self.assertTrue((self.root / "usr/local/etc/mediamtx.yml").is_file())
        self.assertNotIn("mediamtx.service", self.commands().replace("mediamtx-", ""))
        self.assertNotIn("redis", self.commands())

    def test_uninstall_keeps_configuration_account_and_shared_infrastructure(self) -> None:
        result = self.uninstall("--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("bin", "static", "venv", "requirements.txt", "VERSION", "REVISION",
                     "uninstall.sh", ".cache"):
            self.assertFalse((self.install / name).exists(), name)
        self.assertEqual((self.install / "config/collector.yaml").read_text(), self.config_text)
        marker = (self.install / MARKER).read_text().splitlines()
        self.assertIn("state uninstalled", marker)
        self.assertIn(f"account {self.user}", marker)
        self.assertEqual(sorted(p.name for p in self.install.iterdir()), [MARKER, "config"])
        for service in SERVICES:
            self.assertFalse((self.units / service).exists())
        self.assertFalse(self.cli.exists())
        self.assertTrue((self.data / "streams.json").exists())
        self.assertTrue((self.outside / "python3").is_file())
        log = self.commands()
        self.assertIn("systemctl disable --now " + " ".join(SERVICES), log)
        self.assertIn("systemctl daemon-reload", log)
        self.assertNotIn("userdel", log)
        self.assert_shared_infrastructure_untouched()
        self.assertIn(f"Konfiguration erhalten: {self.install}/config/collector.yaml", result.stdout)
        self.assertIn("Wird entfernt:", result.stdout)
        self.assertIn(f"{self.install}/config/collector.yaml (entfernen mit --purge)", result.stdout)

        again = self.uninstall("--yes")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("Das Programm ist bereits entfernt", again.stdout)

        # --purge later removes the remnants, including the account.
        purge = self.uninstall("--purge", "--yes")
        self.assertEqual(purge.returncode, 0, purge.stderr)
        self.assertFalse(self.install.exists())
        self.assertFalse((self.data / "streams.json").exists())
        self.assertFalse((self.data / "system.json").exists())
        self.assertIn(f"userdel {self.user}", self.commands())
        self.assertIn(f"groupdel {self.user}", self.commands())
        self.assert_shared_infrastructure_untouched()

    def test_purge_after_confirmation_removes_all_own_resources(self) -> None:
        result = self.uninstall("--purge", stdin="j\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.install.exists())
        self.assertFalse(self.cli.exists())
        self.assertFalse((self.data / "streams.json").exists())
        self.assertIn(f"{self.data}/streams.json (JSON-Kopie)", result.stdout)
        self.assertIn(f"Dienstkonto und Gruppe {self.user} (vom Installer angelegt)", result.stdout)
        self.assertNotIn("Nicht gelöscht", result.stdout)
        self.assertTrue((self.outside / "python3").is_file())
        self.assert_shared_infrastructure_untouched()

    def test_aborted_confirmation_deletes_nothing(self) -> None:
        before = snapshot(self.root)
        for answer in ("n\n", "", "nein\n"):
            result = self.uninstall("--purge", stdin=answer)
            self.assertEqual(result.returncode, 1, answer)
            self.assertIn("Abgebrochen. Nichts wurde gelöscht.", result.stdout)
            self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.commands(), "")

    def test_missing_marker_deletes_nothing(self) -> None:
        (self.install / MARKER).unlink()
        before = snapshot(self.root)
        result = self.uninstall("--purge", "--yes")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Installationsmarke", result.stderr)
        self.assertIn("Nichts wurde gelöscht.", result.stderr)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.commands(), "")

    def test_damaged_marker_deletes_nothing(self) -> None:
        victim = write(self.outside / "victim.txt", "keep\n")
        original = (self.install / MARKER).read_text()
        for line in ("file ../../outside/victim.txt", f"file {victim}", "file config/collector.yaml",
                     "file bin/../../../outside/victim.txt", "account root", "unknown bin"):
            (self.install / MARKER).write_text(original + line + "\n")
            before = snapshot(self.root)
            result = self.uninstall("--purge", "--yes")
            self.assertEqual(result.returncode, 1, line)
            self.assertIn("Nichts wurde gelöscht.", result.stderr)
            self.assertEqual(snapshot(self.root), before, line)
        self.assertTrue(victim.is_file())
        self.assertEqual(self.commands(), "")

    def test_symlinked_installation_directory_deletes_nothing(self) -> None:
        real = self.root / "real-installation"
        self.install.rename(real)
        self.install.symlink_to(real)
        before = snapshot(self.root)
        result = self.uninstall("--purge", "--yes")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(snapshot(self.root), before)

    def test_purge_keeps_foreign_files_and_does_not_follow_symlinks(self) -> None:
        foreign = [
            write(self.install / "notizen.txt", "operator\n"),
            write(self.install / "bin/eigenes.py", "# operator tool\n"),
            write(self.install / "config/collector.yaml.bak", "backup\n"),
            write(self.install / "venv/lib/python3/site-packages/pkg/fremd.txt", "foreign\n"),
        ]
        # A listed file and a listed directory replaced by symlinks to the outside.
        outside_index = write(self.outside / "index.html", "outside page\n")
        (self.install / "static/index.html").unlink()
        (self.install / "static/index.html").symlink_to(outside_index)
        outside_js = write(self.outside / "js/main.js", "outside script\n")
        shutil.rmtree(self.install / "static/js")
        (self.install / "static/js").symlink_to(outside_js.parent)
        # JSON copy that is a symlink: not the monitor's data.
        outside_json = write(self.outside / "streams.json", "outside data\n")
        (self.data / "streams.json").unlink()
        (self.data / "streams.json").symlink_to(outside_json)
        # Unit drop-in and a unit file without the monitor's signature.
        write(self.units / "mediamtx-api.service.d/override.conf", "[Service]\nNice=5\n")
        write(self.units / "mediamtx-system.service", "[Service]\nExecStart=/usr/bin/other\n")

        result = self.uninstall("--purge", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        for path in foreign:
            self.assertTrue(path.is_file(), path)
        for path, text in ((outside_index, "outside page\n"), (outside_js, "outside script\n"),
                           (outside_json, "outside data\n")):
            self.assertEqual(path.read_text(), text)
        self.assertTrue((self.install / "static/index.html").is_symlink())
        self.assertTrue((self.install / "static/js").is_symlink())
        self.assertTrue((self.data / "streams.json").is_symlink())
        self.assertFalse((self.install / "bin/monitoring_api.py").exists())
        self.assertFalse((self.install / "bin/__pycache__").exists())
        self.assertFalse((self.install / "config/collector.yaml").exists())
        self.assertFalse((self.install / MARKER).exists())
        self.assertTrue((self.units / "mediamtx-api.service.d/override.conf").is_file())
        self.assertTrue((self.units / "mediamtx-system.service").is_file())
        self.assertNotIn("mediamtx-system.service", self.commands())
        out = result.stdout
        self.assertIn(f"{self.install}/static/js (Symlink; nichts darunter gelöscht)", out)
        self.assertIn(f"{self.install}/static/index.html (Symlink statt Datei)", out)
        self.assertIn(f"{self.units}/mediamtx-api.service.d (Drop-in, nicht vom Monitor angelegt)", out)
        self.assertIn(f"{self.units}/mediamtx-system.service (nicht als Monitor-Unit erkennbar)", out)
        for path in foreign:
            self.assertIn(str(path), out)
        self.assert_shared_infrastructure_untouched()

    def test_account_without_installer_record_is_kept(self) -> None:
        shutil.rmtree(self.install)
        self.create_installation(account_created=False)
        result = self.uninstall("--purge", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"Dienstkonto {self.user} (nicht als vom Installer angelegt belegt)", result.stdout)
        self.assertNotIn("userdel", self.commands())
        self.assertNotIn("groupdel", self.commands())

    def test_plan_without_account_record_does_not_promise_its_removal(self) -> None:
        shutil.rmtree(self.install)
        self.create_installation(account_created=False)
        result = self.uninstall(stdin="n\n")
        self.assertIn(f"Dienstkonto {self.user} (nicht als vom Installer angelegt belegt; "
                      "bleibt auch mit --purge)", result.stdout)

    def test_group_with_other_members_is_kept(self) -> None:
        self.env["FAKE_GROUP_MEMBERS"] = "monitoring-reader"
        result = self.uninstall("--purge", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"userdel {self.user}", self.commands())
        self.assertNotIn("groupdel", self.commands())
        self.assertIn("hat weitere Mitglieder: monitoring-reader", result.stdout)

    def test_options(self) -> None:
        help_result = self.uninstall("--help")
        self.assertEqual(help_result.returncode, 0)
        for option in ("--purge", "--yes", "mediamtx-monitor --uninstall"):
            self.assertIn(option, help_result.stdout)
        self.assertEqual(self.uninstall("--unknown").returncode, 2)

    def test_default_installation_requires_root(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("runs as root")
        env = {key: value for key, value in self.env.items() if not key.startswith("MEDIAMTX_MONITOR_")}
        result = subprocess.run(["bash", str(UNINSTALLER), "--yes"], env=env,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Root-Rechte sind erforderlich", result.stderr)


if __name__ == "__main__":
    unittest.main()

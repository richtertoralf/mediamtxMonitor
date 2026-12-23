"""Statische Verträge für die automatische MediaMTX-Lifecycle-Auswahl."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class InstallLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "install.sh").read_text(encoding="utf-8")

    def test_default_install_is_valid_and_has_tested_version(self):
        self.assertIn('while [ "$#" -gt 0 ]; do', self.source)
        self.assertIn('readonly DEFAULT_MEDIAMTX_VERSION="1.23.0"', self.source)
        self.assertIn('readonly MINIMUM_MEDIAMTX_VERSION="1.21.0"', self.source)
        self.assertIn('MEDIAMTX_VERSION="$DEFAULT_MEDIAMTX_VERSION"', self.source)
        self.assertNotIn("--app-only", self.source)

    def test_fresh_configuration_step_handles_the_official_layout(self):
        """Run the installer's config step offline on the official key layout."""
        lines = self.source.splitlines()
        start = next(index for index, line in enumerate(lines)
                     if "konnte nicht sicher automatisch ergänzt werden" in line)
        end = next(index for index in range(start + 1, len(lines))
                   if lines[index] == "PY")
        script = "\n".join(lines[start + 1:end])
        # Excerpt of the official mediamtx.yml: same keys in v1.21.3, v1.22.1 and
        # v1.23.0; v1.23.0 adds the ui settings next to them.
        official = (
            "ui: false\nuiAddress: :8050\n"
            "api: false\napiAddress: :9997\napiEncryption: false\n"
            "rtsp: true # RTSP server\nwebrtc: true\nwebrtcAddress: :8889\n"
            "webrtcEncryption: false\npaths:\n  # example:\n  all_others:\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "mediamtx.yml")
            output = Path(directory, "out.yml")
            source.write_text(official, encoding="utf-8")
            subprocess.run(
                [sys.executable, "-I", "-c", script, str(source),
                 str(ROOT / "config/monitor-preview-path.yml"), str(output),
                 "9997", "8889"],
                check=True,
            )
            result = output.read_text(encoding="utf-8")
        self.assertIn("api: true\n", result)
        self.assertIn("ui: false\nuiAddress: :8050\n", result)
        self.assertIn('apiAddress: "127.0.0.1:9997"', result)
        self.assertRegex(result, r"rtsp: true #\s?RTSP server")
        self.assertEqual(result.count("__preview__"), 1)
        self.assertLess(result.index("__preview__"), result.index("  all_others:"))

    def _run_build_info(self, checkout: Path, target: Path, fake_bin: Path) -> None:
        """Run the installer's build information functions on a checkout."""
        lines = self.source.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("git_in_checkout() {"))
        end = next(i for i in range(start, len(lines))
                   if lines[i] == "}" and lines[i - 1].strip() == "} > \"$target\"")
        functions = "\n".join(lines[start:end + 1])
        subprocess.run(
            ["bash", "-c", f'set -euo pipefail\n{functions}\nSCRIPT_DIR="$1"\nwrite_build_info "$2"',
             "test", str(checkout), str(target)],
            check=True, env={"PATH": f"{fake_bin}:/usr/bin:/bin", "HOME": str(checkout.parent)},
        )

    def test_install_records_commit_branch_and_local_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake_bin = root / "fake-bin"
            fake_bin.mkdir()
            # Tests do not run as root; the fake runs the command as is.
            (fake_bin / "runuser").write_text(
                '#!/usr/bin/env bash\nwhile [ "$1" != -- ]; do shift; done; shift; exec "$@"\n')
            (fake_bin / "runuser").chmod(0o755)
            checkout = root / "checkout"
            checkout.mkdir()
            (checkout / "VERSION").write_text("0.9.0\n")
            git = ["git", "-C", str(checkout), "-c", "user.name=Test",
                   "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
            target = root / "REVISION"

            self._run_build_info(checkout, target, fake_bin)
            self.assertFalse(target.exists(), "outside a checkout the commit stays unknown")

            for arguments in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
                subprocess.run(git + arguments, check=True, capture_output=True)
            commit = subprocess.run(git + ["rev-parse", "HEAD"], check=True,
                                    capture_output=True, text=True).stdout.strip()
            self._run_build_info(checkout, target, fake_bin)
            self.assertEqual(target.read_text(), f"{commit}\nbranch=main\n")

            (checkout / "local.txt").write_text("x\n")
            self._run_build_info(checkout, target, fake_bin)
            self.assertEqual(target.read_text(), f"{commit}\nbranch=main\ndirty=yes\n")
            self.assertIn('write_build_info "$INSTALL_DIR/REVISION"', self.source)

    def test_reuse_checks_shared_mediamtx_without_writing_it(self):
        self.assertIn('INSTALL_MODE=reuse', self.source)
        self.assertIn('path_mediamtx="$(command -v mediamtx', self.source)
        self.assertIn('systemctl show mediamtx.service --property=LoadState --value', self.source)
        self.assertIn('if [ "$foreign_path" = true ]; then', self.source)
        self.assertIn('[ -x "$MEDIAMTX_BIN" ]', self.source)
        self.assertIn('[ -r "$MEDIAMTX_CONFIG" ]', self.source)
        self.assertIn('systemctl is-active --quiet mediamtx.service', self.source)
        self.assertIn('"$MEDIAMTX_BIN" --version', self.source)
        self.assertIn('MediaMTX-Version konnte nicht bestimmt werden', self.source)
        self.assertIn('"$TEMP_DIR/extract/mediamtx" "--validate-conf=$TEMP_DIR/mediamtx.yml"', self.source)

    def test_reuse_requires_monitor_owned_configuration_and_runtime_api(self):
        self.assertNotIn("monitor_config_is_complete", self.source)
        self.assertIn("check_reuse_config.py", self.source)
        self.assertIn('"${MEDIAMTX_API_URL%/}/v3/info"', self.source)
        self.assertIn("read_runtime_version", self.source)
        self.assertIn("python3 fehlt", self.source)
        self.assertIn("Laufende MediaMTX-Runtime", self.source)

    def test_reuse_reports_binary_runtime_version_mismatch_without_restart(self):
        self.assertIn("Installierte MediaMTX-Binary v$existing_version", self.source)
        self.assertIn("laufende Prozess verwendet noch v$runtime_version", self.source)
        self.assertIn("kontrolliert neu gestartet werden", self.source)
        self.assertNotIn("systemctl restart mediamtx", self.source)
        self.assertIn('if [ "$INSTALL_MODE" = fresh ]; then\n  install -o root -g root -m 0755', self.source)
        self.assertIn('if [ "$INSTALL_MODE" = fresh ]; then\n  install -o root -g root -m 0644', self.source)

    def test_reuse_does_not_install_or_start_mediamtx(self):
        self.assertIn('if [ "$INSTALL_MODE" = fresh ]; then\n  install -m 0644 "$SCRIPT_DIR/systemd/mediamtx.service"', self.source)
        self.assertIn('if [ "$INSTALL_MODE" = fresh ]; then\n  systemctl enable --now mediamtx.service', self.source)

    def _run_detection(self, version: str, present: bool) -> str:
        """Run the installer's detection block with stubbed system state (#61)."""
        lines = self.source.splitlines()
        start = lines.index('if [ "$foreign_path" = true ]; then')
        end = next(index for index in range(start + 1, len(lines)) if lines[index] == "fi")
        block = "\n".join(lines[start:end + 1])
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(temp) / "mediamtx"
            binary.write_text("#!/bin/sh\n", encoding="utf-8")
            binary.chmod(0o755)
            config = Path(temp) / "mediamtx.yml"
            config.write_text("", encoding="utf-8")
            flag = "true" if present else "false"
            prelude = "\n".join([
                "set -euo pipefail",
                "systemctl() { return 0; }",
                f"MEDIAMTX_VERSION={version}",
                f"MEDIAMTX_BIN={binary}",
                f"MEDIAMTX_CONFIG={config}",
                "foreign_path=false",
                "path_mediamtx=''",
                f"binary_present={flag}",
                f"config_present={flag}",
                f"unit_present={flag}",
            ])
            result = subprocess.run(["bash", "-c", f"{prelude}\n{block}\necho \"mode=$INSTALL_MODE\""],
                                    check=True, capture_output=True, text=True)
        return result.stdout

    def test_fresh_messages_name_the_used_version_only_in_fresh_mode(self):
        for stale in ("v1.21-Konfiguration", "Fresh-Pfad"):
            self.assertFalse(stale in self.source, f"install.sh still prints {stale!r}")
        for version in ("1.22.1", "1.23.0"):
            output = self._run_detection(version, present=False)
            self.assertIn("mode=fresh", output)
            self.assertIn(f"MediaMTX v{version} wird installiert.", output)
            self.assertIn(f"aus der mediamtx.yml von Release v{version} erzeugt", output)
            self.assertIn("API, RTSP, WebRTC und die Vorschauregel", output)
        output = self._run_detection("1.23.0", present=True)
        self.assertIn("mode=reuse", output)
        self.assertIn("MediaMTX wird unverändert weiterverwendet.", output)
        self.assertNotIn("1.23.0", output)
        self.assertNotIn("mediamtx.yml von Release", output)

    def test_partial_installation_aborts_before_mutation(self):
        self.assertIn('Unvollständige MediaMTX-Installation erkannt.', self.source)
        self.assertIn('Die Installation wurde nicht verändert.', self.source)
        self.assertIn('exit 1', self.source)

    def test_foreign_path_and_known_alternate_unit_are_conflicts(self):
        self.assertIn('Eine andere MediaMTX-Binary ist im PATH sichtbar', self.source)
        self.assertIn('case "$unit_load_state" in', self.source)
        self.assertIn('loaded|masked)', self.source)
        self.assertIn('[ -z "$path_mediamtx" ]', self.source)

    def test_install_adds_uninstaller_and_marker_and_takes_over_uninstall_remnants(self):
        source = self.source
        # The uninstaller runs as root, so it must not belong to the service account.
        self.assertIn('install -o root -g root -m 0755 "$SCRIPT_DIR/uninstall.sh" "$INSTALL_DIR/uninstall.sh"', source)
        self.assertIn('--write-marker "$INSTALL_DIR" --account-created', source)
        self.assertIn('--write-marker "$INSTALL_DIR" --previous "$MARKER"', source)
        self.assertLess(source.index("python3 -m venv"), source.index("--write-marker"))
        # Remnants of an uninstall without --purge: configuration and account are reused,
        # program files must be gone, foreign files keep their owner.
        self.assertIn("grep -qx 'state uninstalled' \"$MARKER\"", source)
        self.assertIn('existing_targets+=("$INSTALL_DIR/$item")', source)
        self.assertIn('if [ "$REINSTALL" = true ] && [ -f "$INSTALL_DIR/config/collector.yaml" ]; then\n  KEEP_CONFIG=true', source)
        self.assertIn('[ "$KEEP_CONFIG" = true ] || python3 - "$INSTALL_DIR/config/collector.yaml"', source)
        self.assertNotIn('chown -R "$SERVICE_USER:$SERVICE_GROUP" "$INSTALL_DIR"\n', source)
        self.assertIn('getent passwd "$SERVICE_USER" >/dev/null 2>&1; then\n  printf \'Dienstkonto %s wird übernommen', source)
        self.assertLess(source.index("REINSTALL=false"), source.index("\napt_update || fail"))

    def test_package_errors_abort_before_the_monitor_is_set_up(self):
        """Missing packages are installed, present ones upgraded; an apt error stops (#40)."""
        source = self.source
        self.assertTrue(source.startswith("#!/bin/bash\nset -Eeuo pipefail\n"))
        block = source.split("apt-get install -y --no-install-recommends", 1)[1].split("\n\n", 1)[0]
        self.assertNotIn("||", block)
        self.assertIn("-o Dpkg::Options::=--force-confold", block)
        # apt waits for the dpkg lock of another package manager itself.
        self.assertIn('-o DPkg::Lock::Timeout="$APT_LOCK_TIMEOUT"', block)
        self.assertIn("redis-server", block)
        self.assertLess(source.index("apt-get install -y"), source.index("groupadd --system"))
        self.assertLess(source.index("apt-get install -y"), source.index('install -d -o "$SERVICE_USER"'))

    def _run_apt_update(self, locked: int, fail_other: bool = False, timeout: int = 600):
        """Run the installer's apt_update with an apt-get stub; returns (status, output, calls)."""
        lines = self.source.splitlines()
        start = lines.index("apt_update() {")
        end = lines.index("}", start)
        function = "\n".join(lines[start:end + 1])
        with tempfile.TemporaryDirectory() as temp:
            stub = Path(temp) / "apt-get"
            stub.write_text(
                "#!/bin/bash\n"
                f"echo call >> {temp}/calls\n"
                f"left=$(cat {temp}/locked)\n"
                "if [ \"$left\" -gt 0 ]; then\n"
                f"  echo $((left - 1)) > {temp}/locked\n"
                "  echo 'E: Could not get lock /var/lib/apt/lists/lock. It is held by process 4242 (unattended-upgr)' >&2\n"
                "  exit 100\n"
                "fi\n"
                + ("echo 'E: Failed to fetch' >&2; exit 100\n" if fail_other else "echo 'Reading package lists...'\n"),
                encoding="utf-8")
            stub.chmod(0o755)
            (Path(temp) / "locked").write_text(f"{locked}\n", encoding="utf-8")
            script = "\n".join([
                "set -Eeuo pipefail",
                f"PATH={temp}:$PATH",
                f"APT_LOCK_TIMEOUT={timeout}",
                "APT_LOCK_INTERVAL=0",
                function,
                "apt_update",
            ])
            result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            calls = (Path(temp) / "calls").read_text(encoding="utf-8").count("call")
        return result.returncode, result.stdout, calls

    def test_apt_update_waits_while_another_package_manager_holds_the_lock(self):
        """A fresh VM often runs unattended-upgrades right after boot."""
        status, output, calls = self._run_apt_update(locked=2)
        self.assertEqual(status, 0, output)
        self.assertEqual(calls, 3)
        self.assertEqual(output.count("apt wird von einem anderen Paketmanager benutzt"), 2)
        self.assertIn("Reading package lists...", output)
        # After the timeout the lock error ends the installation.
        status, output, calls = self._run_apt_update(locked=1000, timeout=0)
        self.assertEqual(status, 100)
        self.assertEqual(calls, 1)
        self.assertIn("Could not get lock", output)
        # Any other error is not retried.
        status, output, calls = self._run_apt_update(locked=0, fail_other=True)
        self.assertEqual(status, 100)
        self.assertEqual(calls, 1)
        self.assertIn("E: Failed to fetch", output)

    def test_detection_precedes_mutation(self):
        detection = self.source.index('path_mediamtx=')
        apt_update = self.source.index('\napt_update || fail')
        user_creation = self.source.index('groupadd --system')
        self.assertLess(detection, apt_update)
        self.assertLess(detection, user_creation)


if __name__ == "__main__":
    unittest.main()

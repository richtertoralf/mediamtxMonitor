"""Journal entries of the collector for path and snapshot state changes (#37)."""

import logging
import unittest
from pathlib import Path
from unittest import mock

from bin import mediamtx_collector
from bin.mediamtx_client import MediaMTXHTTPError
from bin.redis_store import RedisStore
from tests.test_mediamtx_v1_22 import V122Client
from tests.test_redis_contract import RecordingRedis


class CollectorJournalTests(unittest.TestCase):
    def setUp(self):
        self.redis = RecordingRedis()
        self.client = V122Client()
        self.client.paths = {"cam": {}}
        mediamtx_collector.r = self.redis
        mediamtx_collector.snapshot_store = RedisStore(self.redis)
        mediamtx_collector.mediamtx_client = self.client
        mediamtx_collector.reset_poll_cache()

    def collect(self, timestamp):
        """Run one cycle and return its INFO and WARNING journal lines."""
        logger = logging.getLogger()
        records = []
        handler = logging.Handler(level=logging.INFO)
        handler.emit = records.append
        previous_level = logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            with (
                mock.patch.object(Path, "write_text"),
                mock.patch.object(mediamtx_collector.time, "time", return_value=timestamp),
            ):
                mediamtx_collector.collect_and_store()
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous_level)
        self.assertFalse([record for record in records if record.levelno >= logging.ERROR])
        return [record.getMessage() for record in records]

    def test_path_start_and_stop_are_logged_once_per_change(self):
        self.assertEqual(self.collect(100.0), ["Pfad cam bereit (Quelle srtConn)"])
        self.assertEqual(self.collect(101.0), [])

        self.client.paths = {"cam": {"available": False, "online": False}, "new": {}}
        self.assertEqual(self.collect(102.0), [
            "Pfad new bereit (Quelle srtConn)",
            "Pfad cam nicht mehr bereit",
        ])
        # A path that leaves the list (dynamic path without publisher) stops as well.
        self.client.paths = {"cam": {"available": False, "online": False}}
        self.assertEqual(self.collect(103.0), ["Pfad new nicht mehr bereit"])
        self.assertEqual(self.collect(104.0), [])

    def test_available_without_online_is_not_running(self):
        self.client.paths = {"cam": {"online": False}}
        self.assertEqual(self.collect(100.0), [])

    def test_snapshot_expiry_and_recovery_are_logged_once(self):
        self.collect(100.0)
        # The window is the snapshot validity: three collector intervals.
        valid_until = 100.0 + mediamtx_collector.VALIDITY_INTERVALS * mediamtx_collector.INTERVAL

        failing = mock.patch.object(
            self.client, "get_json",
            side_effect=MediaMTXHTTPError("http://localhost:9997/v3/info", 500),
        )
        with failing:
            # Failures inside the validity window do not report an old snapshot.
            self.assertFalse(any("Snapshot" in line for line in self.collect(valid_until)))
            expired = [line for line in self.collect(valid_until + 1) if "Snapshot" in line]
            self.assertEqual(len(expired), 1)
            self.assertRegex(expired[0], r"^Snapshot seit \d+ s nicht aktualisiert; ")
            self.assertFalse(any("Snapshot" in line for line in self.collect(valid_until + 2)))

        recovered = [line for line in self.collect(110.0) if "Snapshot" in line]
        self.assertEqual(recovered, ["Snapshot wieder aktuell nach 10 s ohne Aktualisierung."])
        self.assertFalse(any("Snapshot" in line for line in self.collect(111.0)))

    def test_a_blocked_cycle_reports_the_gap_when_it_writes(self):
        # A cycle stuck in Redis cannot check the expiry while it waits; its
        # late write still reports the gap since the previous snapshot.
        self.collect(100.0)
        with self.assertLogs(level="INFO") as logs:
            mediamtx_collector._log_snapshot_written(112.0)
        self.assertEqual(logs.output, [
            "INFO:root:Snapshot wieder aktuell nach 12 s ohne Aktualisierung.",
        ])
        with self.assertNoLogs(level="INFO"):
            mediamtx_collector._log_snapshot_written(113.0)

    def test_regular_cycles_write_no_info_lines(self):
        self.collect(100.0)
        self.assertEqual(self.collect(101.0), [])


if __name__ == "__main__":
    unittest.main()

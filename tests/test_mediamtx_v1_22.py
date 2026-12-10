"""Fields and endpoints added in MediaMTX v1.22, with v1.21 compatibility."""

import json
import unittest
from pathlib import Path
from unittest import mock

from bin import mediamtx_collector
from bin.mediamtx_client import MediaMTXHTTPError
from bin.protocol_metrics import build_protocol_metrics
from bin.redis_store import RedisStore
from bin.stream_normalizer import normalize_stream
from tests.test_redis_contract import META_KEY, SNAPSHOT_KEY, RecordingRedis, srt_forward

FORWARDS = "/v3/paths/forward-dests/list"
READERS = "/v3/paths/readers/list"


class V122Client:
    """Control API fake that reports v1.22 path counts when they are set."""

    def __init__(self):
        self.paths = {"cam": {}, "master": {}}
        self.forwards = {"cam": [], "master": []}
        self.reader_pages = {}
        self.failing_readers = False
        self.calls = []

    def build_url(self, endpoint):
        return f"http://localhost:9997{endpoint}"

    def get_json(self, endpoint, params=None):
        self.calls.append((endpoint, dict(params or {})))
        if endpoint == "/v3/info":
            return {"version": "v1.22.1", "started": "2026-12-10T08:00:00Z"}
        if endpoint == "/v3/paths/list":
            return {"pageCount": 1, "items": [{
                "name": name, "available": True, "online": True,
                "source": {"type": "srtConn", "id": f"{name}-pub"},
                **({"readers": []} if "readers" not in fields else {}),
                **fields,
            } for name, fields in self.paths.items()]}
        if endpoint == FORWARDS:
            return {"pageCount": 1, "items": self.forwards.get(params["path"], [])}
        if endpoint == READERS:
            if self.failing_readers:
                raise MediaMTXHTTPError(self.build_url(endpoint), 500)
            pages = self.reader_pages.get(params["path"], [[]])
            page = int(params.get("page", 0))
            return {"pageCount": len(pages), "itemCount": sum(map(len, pages)),
                    "items": pages[page]}
        return {"items": []}

    def count(self, endpoint):
        return sum(1 for called, _ in self.calls if called == endpoint)


class CollectorV122Tests(unittest.TestCase):
    def setUp(self):
        self.redis = RecordingRedis()
        self.client = V122Client()
        mediamtx_collector.r = self.redis
        mediamtx_collector.snapshot_store = RedisStore(self.redis)
        mediamtx_collector.mediamtx_client = self.client
        mediamtx_collector.reset_poll_cache()

    def collect(self, timestamp):
        self.client.calls.clear()
        with (
            mock.patch.object(Path, "write_text"),
            mock.patch.object(mediamtx_collector.time, "time", return_value=timestamp),
        ):
            mediamtx_collector.collect_and_store()
        snapshot = json.loads(self.redis.values[SNAPSHOT_KEY])
        meta = json.loads(self.redis.values[META_KEY])
        return {entry["name"]: entry for entry in snapshot}, meta

    # forwardDestCount

    def test_zero_forward_count_skips_the_query_and_is_authoritative(self):
        self.client.paths = {"cam": {"forwardDestCount": 0}, "master": {"forwardDestCount": 0}}
        streams, meta = self.collect(100.0)
        self.assertEqual(self.client.count(FORWARDS), 0)
        self.assertEqual(streams["cam"]["forwardDestinations"], [])
        self.assertEqual(
            streams["cam"]["forward_observation"],
            {"status": "ok", "measured_at": 100.0, "valid_until": 115.0},
        )
        self.assertEqual(meta["sections"]["forwards"]["status"], "ok")

    def test_missing_or_invalid_forward_count_queries_as_before(self):
        for value in (None, -1, "0", True, 1.0):
            with self.subTest(value=value):
                mediamtx_collector.reset_poll_cache()
                self.client.paths = {"cam": {} if value is None else {"forwardDestCount": value}}
                self.collect(100.0)
                self.assertEqual(self.client.count(FORWARDS), 1)

    def test_positive_forward_count_queries_the_full_list(self):
        self.client.paths = {"master": {"forwardDestCount": 1}}
        self.client.forwards["master"] = [srt_forward("f1", 1_000)]
        streams, _ = self.collect(100.0)
        self.assertEqual(self.client.count(FORWARDS), 1)
        self.assertEqual([d["id"] for d in streams["master"]["forwardDestinations"]], ["f1"])

    def test_count_zero_ends_the_state_and_a_new_destination_starts_fresh(self):
        self.client.paths = {"master": {"forwardDestCount": 1}}
        self.client.forwards["master"] = [srt_forward("f1", 0)]
        self.collect(100.0)
        self.client.forwards["master"] = [srt_forward("f1", 2_000_000)]
        streams, _ = self.collect(105.0)
        self.assertEqual(
            streams["master"]["forwardDestinations"][0]["transmission"]["status"], "sending"
        )

        self.client.paths = {"master": {"forwardDestCount": 0}}
        self.client.forwards["master"] = []
        streams, _ = self.collect(110.0)
        self.assertEqual(streams["master"]["forwardDestinations"], [])
        self.assertEqual(mediamtx_collector.poll_cache.forward_transmissions, {})

        # The same destination reappears: no old measurement counts as fresh.
        self.client.paths = {"master": {"forwardDestCount": 1}}
        self.client.forwards["master"] = [srt_forward("f1", 3_000_000)]
        streams, _ = self.collect(115.0)
        transmission = streams["master"]["forwardDestinations"][0]["transmission"]
        self.assertEqual((transmission["status"], transmission["reason"]), ("unknown", "first_sample"))

    def test_forward_queries_drop_for_paths_without_destinations(self):
        """API requests per forward refresh, 10 paths, one with a destination."""
        names = [f"cam{i}" for i in range(10)]
        self.client.forwards = {name: [] for name in names}
        self.client.forwards["cam0"] = [srt_forward("f1", 1_000)]

        self.client.paths = {name: {} for name in names}
        self.collect(100.0)
        before = len(self.client.calls)

        mediamtx_collector.reset_poll_cache()
        self.client.paths = {
            name: {"forwardDestCount": 1 if name == "cam0" else 0} for name in names
        }
        self.collect(100.0)
        after = len(self.client.calls)

        self.assertEqual(before - after, 9)

    # readerCount and /v3/paths/readers/list

    def test_complete_embedded_readers_need_no_extra_query(self):
        self.client.paths = {"cam": {"readerCount": 1, "readers": [{"type": "srtConn", "id": "r1"}]}}
        streams, _ = self.collect(100.0)
        self.assertEqual(self.client.count(READERS), 0)
        self.assertEqual([r["id"] for r in streams["cam"]["readers"]], ["r1"])

    def test_zero_readers_need_no_query(self):
        self.client.paths = {"cam": {"readerCount": 0, "readers": []}}
        self.collect(100.0)
        self.assertEqual(self.client.count(READERS), 0)

    def test_missing_array_uses_the_paginated_reader_list(self):
        self.client.paths = {"cam": {"readerCount": 2, "readers": None}}
        self.client.reader_pages["cam"] = [
            [{"type": "srtConn", "id": "r1"}],
            [{"type": "rtspSession", "id": "r2"}],
        ]
        streams, meta = self.collect(100.0)
        self.assertEqual(self.client.count(READERS), 2)
        self.assertEqual(
            [(r["type"], r["id"]) for r in streams["cam"]["readers"]],
            [("srtConn", "r1"), ("rtspSession", "r2")],
        )
        # The listed reader types get their detail lists as usual.
        self.assertEqual(self.client.count("/v3/rtsp/sessions/list"), 1)
        self.assertEqual(meta["sections"]["details"]["status"], "ok")

    def test_incomplete_array_uses_the_reader_list(self):
        self.client.paths = {"cam": {"readerCount": 2, "readers": [{"type": "srtConn", "id": "r1"}]}}
        self.client.reader_pages["cam"] = [[
            {"type": "srtConn", "id": "r1"}, {"type": "srtConn", "id": "r2"},
        ]]
        streams, _ = self.collect(100.0)
        self.assertEqual([r["id"] for r in streams["cam"]["readers"]], ["r1", "r2"])

    def test_failed_reader_list_is_incomplete_not_absent(self):
        self.client.paths = {"cam": {"readerCount": 2, "readers": [{"type": "srtConn", "id": "r1"}]}}
        self.client.failing_readers = True
        streams, meta = self.collect(100.0)
        self.assertEqual([r["id"] for r in streams["cam"]["readers"]], ["r1"])
        self.assertEqual(meta["sections"]["details"]["status"], "incomplete")
        self.assertEqual(meta["sections"]["details"]["failed"], [READERS])
        self.assertEqual(meta["sections"]["paths"]["status"], "ok")

    # recording

    def test_recording_state_reaches_the_snapshot(self):
        self.client.paths = {
            "cam": {"recording": True}, "master": {"recording": False}, "old": {},
        }
        streams, _ = self.collect(100.0)
        self.assertIs(streams["cam"]["recording"], True)
        self.assertIs(streams["master"]["recording"], False)
        self.assertNotIn("recording", streams["old"])


class NormalizationV122Tests(unittest.TestCase):
    def test_recording_is_kept_only_as_a_boolean(self):
        for raw, expected in ((True, True), (False, False)):
            self.assertIs(normalize_stream({"recording": raw}, {}, None, [])["recording"], expected)
        for raw in (None, "true", 1):
            self.assertNotIn("recording", normalize_stream({"recording": raw}, {}, None, []))
        self.assertNotIn("recording", normalize_stream({}, {}, None, []))

    def test_rtsp_transport_prefers_the_v1_22_field_names(self):
        new = build_protocol_metrics("rtspSession", {
            "transportProtocol": "TCP", "transport": "TCP",
            "transportProfile": "SAVP", "profile": "SAVP",
        }, "reader", {})
        old = build_protocol_metrics("rtspSession", {"transport": "UDP", "profile": "AVP"}, "reader", {})
        only_new = build_protocol_metrics("rtspsSession", {"transportProtocol": "UDP"}, "publisher", {})
        self.assertEqual(new["metadata"], {"transport": "TCP", "transport_profile": "SAVP"})
        self.assertEqual(old["metadata"], {"transport": "UDP", "transport_profile": "AVP"})
        self.assertEqual(only_new["metadata"], {"transport": "UDP"})

    def test_moq_transport_keeps_its_own_meaning(self):
        metrics = build_protocol_metrics("moqSession", {"transport": "quic", "profile": "x"}, "reader", {})
        self.assertEqual(metrics["metadata"], {"transport": "quic"})


if __name__ == "__main__":
    unittest.main()

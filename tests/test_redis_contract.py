import json
import re
import unittest
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bin import mediamtx_collector, system_monitor
from bin.mediamtx_client import MediaMTXHTTPError, MediaMTXRequestError
from bin.redis_keys import (
    preview_paths_key,
    stream_snapshot_freshness_key,
    stream_snapshot_meta_key,
)
from bin.redis_store import RedisStore
from tests.test_srt_health import FakeRedis


SNAPSHOT_KEY = mediamtx_collector.REDIS_KEY
META_KEY = stream_snapshot_meta_key(SNAPSHOT_KEY)
SYSTEM_KEY = system_monitor.REDIS_KEY
ARCHITECTURE = Path(__file__).resolve().parents[1] / "docs" / "ARCHITECTURE.md"

NUMBER = (int, float)
# Fields a consumer may rely on, with their JSON types when MediaMTX or the
# host provides them. The contract section of ARCHITECTURE.md names the same.
PATH_CONTRACT = {
    "name": str,
    "available": bool,
    "online": bool,
    "onlineTime": str,
    "recording": bool,
    "inboundBytes": int,
    "source.type": str,
    "source.bitrate_mbps": NUMBER,
    "source.transport_rtt_ms": NUMBER,
    "source.srt_latency_ms": NUMBER,
    "source.srt_health.rtt_ms": NUMBER,
    "source.window_metrics.events.10s": dict,
    "source.window_metrics.events.60s": dict,
    "forward_observation": dict,
    "forwardDestinations": list,
}
EVENT_CONTRACT = dict.fromkeys((
    "drop_packets", "belated_packets", "undecrypt_packets",
    "loss_packets", "retrans_packets",
), NUMBER)
FORWARD_CONTRACT = {"id": str, "type": str, "state": str, "transmission": dict}
SYSTEM_CONTRACT = {
    "timestamp": NUMBER,
    "valid_until": NUMBER,
    "cpu.logical_cores": int,
    "cpu.busy_percent": NUMBER,
    "cpu.steal_percent": NUMBER,
    "cpu.iowait_percent": NUMBER,
    "cpu.hints": list,
    "memory.total": int,
    "memory.available": int,
    "memory.percent": NUMBER,
    "net_mbit_rx": NUMBER,
    "net_mbit_tx": NUMBER,
}
MISSING = object()


def field(entry, dotted_path):
    """Return one contract field by its documented path, or ``MISSING``."""
    value = entry
    for part in dotted_path.split("."):
        if not isinstance(value, dict) or part not in value:
            return MISSING
        value = value[part]
    return value


class RecordingRedis(FakeRedis):
    """Fake Redis that records which keys each pipeline wrote together."""

    def __init__(self):
        super().__init__()
        self.transactions = []

    def pipeline(self):
        redis_client = self

        class Pipeline:
            def __init__(self):
                self.operations = []

            def set(self, key, value, ex=None):
                self.operations.append((key, value, ex))
                return self

            def execute(self):
                redis_client.transactions.append([key for key, _, _ in self.operations])
                for key, value, ex in self.operations:
                    redis_client.set(key, value, ex=ex)

        return Pipeline()


class OutageRedis(RecordingRedis):
    """Fake Redis that refuses every command while ``down`` is set."""

    def __init__(self):
        super().__init__()
        self.down = False

    def _refuse_while_down(self):
        if self.down:
            raise mediamtx_collector.RedisError("Connection refused")

    def get(self, key):
        self._refuse_while_down()
        return super().get(key)

    def set(self, key, value, ex=None):
        self._refuse_while_down()
        return super().set(key, value, ex=ex)

    def zadd(self, key, members):
        self._refuse_while_down()
        return super().zadd(key, members)

    def zremrangebyscore(self, key, minimum, maximum):
        self._refuse_while_down()
        return super().zremrangebyscore(key, minimum, maximum)

    def expire(self, key, seconds):
        self._refuse_while_down()
        return super().expire(key, seconds)

    def zrangebyscore(self, key, minimum, maximum):
        self._refuse_while_down()
        return super().zrangebyscore(key, minimum, maximum)


class ContractClient:
    def __init__(self):
        self.paths = ["cam", "master"]
        self.forwards = {"cam": [], "master": []}
        self.failing_forwards = set()
        self.failing_details = False

    def build_url(self, endpoint):
        return f"http://localhost:9997{endpoint}"

    def get_json(self, endpoint, params=None):
        if endpoint == "/v3/info":
            return {"version": "1.21.3", "started": "2026-11-15T08:00:00Z"}
        if endpoint == "/v3/paths/list":
            return {"pageCount": 1, "items": [{
                "name": name, "available": True, "online": True,
                "source": {"type": "srtConn", "id": f"{name}-pub"}, "readers": [],
            } for name in self.paths]}
        if endpoint == "/v3/srt/conns/list":
            if self.failing_details:
                raise MediaMTXRequestError("detail list unavailable")
            return {"items": []}
        if endpoint == "/v3/paths/forward-dests/list":
            name = (params or {}).get("path")
            if name in self.failing_forwards:
                raise MediaMTXHTTPError(self.build_url(endpoint), 500)
            return {"pageCount": 1, "items": self.forwards.get(name, [])}
        return {"items": []}


def srt_forward(forward_id, sent, state="forwarding"):
    return {
        "id": forward_id, "pos": 0, "type": "srt", "state": state,
        "created": "2026-11-15T08:00:00Z", "outboundBytes": sent,
        "typeSpecific": {"remoteAddr": "203.0.113.5:9000", "bytesSent": sent},
    }


class CollectorTestCase(unittest.TestCase):
    client_class = ContractClient

    def setUp(self):
        self.redis = RecordingRedis()
        self.client = self.client_class()
        mediamtx_collector.r = self.redis
        mediamtx_collector.snapshot_store = RedisStore(self.redis)
        mediamtx_collector.mediamtx_client = self.client
        mediamtx_collector.reset_poll_cache()

    def collect(self, timestamp):
        with (
            mock.patch.object(Path, "write_text"),
            mock.patch.object(mediamtx_collector.time, "time", return_value=timestamp),
        ):
            mediamtx_collector.collect_and_store()
        snapshot = json.loads(self.redis.values[SNAPSHOT_KEY])
        meta = json.loads(self.redis.values[META_KEY])
        return {entry["name"]: entry for entry in snapshot}, meta


class RedisContractTests(CollectorTestCase):
    def test_meta_names_contract_node_generation_and_validity(self):
        _, meta = self.collect(100.0)
        self.assertEqual(meta["contract_version"], 1)
        self.assertEqual(meta["node_id"], "local")
        self.assertEqual(meta["sequence"], 1)
        self.assertEqual(meta["collected_at"], 100.0)
        self.assertEqual(meta["valid_until"], 103.0)
        self.assertEqual(
            meta["mediamtx"],
            {"version": "1.21.3", "started": "2026-11-15T08:00:00Z"},
        )
        self.assertEqual(set(meta["sections"]), {"paths", "details", "forwards"})
        self.assertEqual(meta["sections"]["paths"]["measured_at"], 100.0)

        _, later = self.collect(101.0)
        self.assertEqual(later["generation"], meta["generation"])
        self.assertEqual(later["sequence"], 2)

    def test_snapshot_and_meta_are_written_in_one_transaction(self):
        self.collect(100.0)
        self.assertIn(
            sorted([
                SNAPSHOT_KEY,
                stream_snapshot_freshness_key(SNAPSHOT_KEY),
                preview_paths_key(SNAPSHOT_KEY),
                META_KEY,
            ]),
            [sorted(keys) for keys in self.redis.transactions],
        )

    def test_cached_forwards_keep_their_own_measurement_time(self):
        self.collect(100.0)
        streams, meta = self.collect(102.0)
        self.assertEqual(meta["collected_at"], 102.0)
        self.assertEqual(meta["sections"]["forwards"]["measured_at"], 100.0)
        self.assertEqual(meta["sections"]["forwards"]["valid_until"], 115.0)
        self.assertEqual(
            streams["cam"]["forward_observation"],
            {"status": "ok", "measured_at": 100.0, "valid_until": 115.0},
        )

    def test_empty_successful_query_is_authoritative(self):
        streams, meta = self.collect(100.0)
        self.assertEqual(streams["cam"]["forwardDestinations"], [])
        self.assertEqual(streams["cam"]["forward_observation"]["status"], "ok")
        self.assertEqual(meta["sections"]["forwards"]["status"], "ok")

    def test_failed_query_is_distinguishable_from_an_empty_list(self):
        self.client.forwards["master"] = [srt_forward("f1", 1_000)]
        self.client.failing_forwards = {"master"}
        streams, meta = self.collect(100.0)
        self.assertEqual(streams["master"]["forwardDestinations"], [])
        self.assertEqual(
            streams["master"]["forward_observation"],
            {"status": "error", "measured_at": None, "valid_until": None},
        )
        self.assertEqual(streams["cam"]["forward_observation"]["status"], "ok")
        self.assertEqual(meta["sections"]["forwards"]["status"], "incomplete")
        # The rest of the snapshot stays fresh.
        self.assertEqual(meta["sections"]["paths"]["status"], "ok")

    def test_path_seen_between_refreshes_is_pending(self):
        self.collect(100.0)
        self.client.paths.append("late")
        streams, meta = self.collect(101.0)
        self.assertEqual(streams["late"]["forward_observation"]["status"], "pending")
        self.assertEqual(meta["sections"]["forwards"]["status"], "incomplete")

    def test_failed_detail_list_marks_details_incomplete(self):
        self.client.failing_details = True
        _, meta = self.collect(100.0)
        self.assertEqual(meta["sections"]["details"]["status"], "incomplete")
        self.assertEqual(meta["sections"]["details"]["failed"], ["/v3/srt/conns/list"])
        self.assertEqual(meta["sections"]["paths"]["status"], "ok")

    def test_transmission_evidence_reaches_the_snapshot(self):
        self.client.forwards["master"] = [srt_forward("f1", 0)]
        streams, _ = self.collect(100.0)
        first = streams["master"]["forwardDestinations"][0]["transmission"]
        self.assertEqual((first["status"], first["reason"]), ("unknown", "first_sample"))

        self.client.forwards["master"] = [srt_forward("f1", 2_000_000)]
        streams, _ = self.collect(105.0)
        sending = streams["master"]["forwardDestinations"][0]["transmission"]
        self.assertEqual(sending["status"], "sending")
        self.assertEqual((sending["since"], sending["since_observed"]), (105.0, True))

        self.client.forwards["master"] = [srt_forward("f1", 2_000_000, state="idle")]
        streams, _ = self.collect(110.0)
        ended = streams["master"]["forwardDestinations"][0]["transmission"]
        self.assertEqual((ended["status"], ended["reason"]), ("not_sending", "state_idle"))
        self.assertEqual(ended["ended_at"], 110.0)
        self.assertEqual(ended["last_growth_at"], 105.0)

    def test_failed_query_keeps_state_for_the_next_comparison(self):
        self.client.forwards["master"] = [srt_forward("f1", 0)]
        self.collect(100.0)
        self.client.failing_forwards = {"master"}
        self.collect(105.0)
        self.client.failing_forwards = set()
        self.client.forwards["master"] = [srt_forward("f1", 1_000)]
        streams, _ = self.collect(110.0)
        transmission = streams["master"]["forwardDestinations"][0]["transmission"]
        self.assertEqual(transmission["status"], "sending")

    def test_removed_forward_is_absent_from_an_authoritative_list(self):
        self.client.forwards["master"] = [srt_forward("f1", 0)]
        self.collect(100.0)
        self.client.forwards["master"] = []
        streams, _ = self.collect(105.0)
        self.assertEqual(streams["master"]["forwardDestinations"], [])
        self.assertEqual(streams["master"]["forward_observation"]["status"], "ok")
        self.assertEqual(mediamtx_collector.poll_cache.forward_transmissions, {})

    def test_new_generation_starts_without_evidence(self):
        self.client.forwards["master"] = [srt_forward("f1", 0)]
        _, before = self.collect(100.0)
        self.client.forwards["master"] = [srt_forward("f1", 1_000)]
        mediamtx_collector.reset_poll_cache()
        streams, after = self.collect(105.0)
        self.assertNotEqual(after["generation"], before["generation"])
        self.assertEqual(after["sequence"], 1)
        transmission = streams["master"]["forwardDestinations"][0]["transmission"]
        self.assertEqual(transmission["reason"], "first_sample")

    def test_failed_path_list_leaves_the_old_state_to_expire(self):
        self.collect(100.0)

        class Broken(ContractClient):
            def get_json(self, endpoint, params=None):
                if endpoint == "/v3/paths/list":
                    raise MediaMTXRequestError("paths unavailable")
                return super().get_json(endpoint, params)

        mediamtx_collector.mediamtx_client = Broken()
        with self.assertLogs(level="WARNING"):
            _, meta = self.collect(110.0)
        # Nothing new was written; the old meta is past its validity.
        self.assertEqual(meta["collected_at"], 100.0)
        self.assertLess(meta["valid_until"], 110.0)

    def test_redis_outage_skips_the_write_and_the_next_cycle_recovers(self):
        # The units only want redis-server, so a Redis stop leaves the
        # collector running; it must neither raise nor need a restart.
        class GrowingClient(ContractClient):
            polls = 0

            def get_json(self, endpoint, params=None):
                data = super().get_json(endpoint, params)
                if endpoint == "/v3/paths/list":
                    self.polls += 1
                    for item in data["items"]:
                        item["inboundBytes"] = 1_000_000 + 250_000 * self.polls
                        item["inboundFramesInError"] = 0
                return data

        self.redis = OutageRedis()
        mediamtx_collector.r = self.redis
        mediamtx_collector.snapshot_store = RedisStore(self.redis)
        mediamtx_collector.mediamtx_client = GrowingClient()
        _, before = self.collect(100.0)

        self.redis.down = True
        with self.assertLogs(level="ERROR") as logs:
            _, during = self.collect(101.0)
        self.assertIn("Connection refused", "\n".join(logs.output))
        self.assertEqual(during, before)

        self.redis.down = False
        streams, after = self.collect(102.0)
        self.assertEqual(after["collected_at"], 102.0)
        self.assertEqual(after["generation"], before["generation"])
        self.assertGreater(after["sequence"], before["sequence"])
        # The rate spans the outage from the last stored counter sample.
        self.assertEqual(streams["cam"]["source"]["bitrate_mbps"], 2.0)


class PublisherClient(ContractClient):
    """MediaMTX with an SRT, an RTMP, an idle and an unreachable pull path."""

    def __init__(self):
        super().__init__()
        self.paths = []
        self.srt_id = "srt-1"
        self.srt_counters = dict.fromkeys((
            "packetsReceivedDrop", "packetsReceivedBelated",
            "packetsReceivedUndecrypt", "packetsReceivedLoss",
            "packetsReceivedRetrans",
        ), 100)
        self.rtmp_bytes = 1_000_000
        self.forwards = {"cam": [srt_forward("f1", 1_000)]}

    def path(self, name, source, **fields):
        return {
            "name": name, "available": True, "online": True,
            "onlineTime": "2026-11-15T08:00:00Z", "recording": False,
            "inboundBytes": 5_000, "source": source, "readers": [], **fields,
        }

    def get_json(self, endpoint, params=None):
        if endpoint == "/v3/paths/list":
            return {"pageCount": 1, "items": [
                self.path("cam", {"type": "srtConn", "id": self.srt_id}, recording=True),
                self.path("studio", {"type": "rtmpConn", "id": "rtmp-1"}),
                self.path(
                    "idle", None, available=False, online=False,
                    onlineTime=None, inboundBytes=0,
                ),
                # As MediaMTX v1.23.0 reports a source it cannot reach.
                self.path(
                    "pull", {"type": "srtSource", "id": ""}, available=False,
                    onlineTime="0001-01-01T00:00:00Z", inboundBytes=0,
                ),
            ]}
        if endpoint == "/v3/srt/conns/list" and not self.failing_details:
            return {"items": [{
                "id": self.srt_id, "bytesReceived": 9_000,
                "mbpsReceiveRate": 4.8123, "msRTT": 38.456,
                "msReceiveTsbPdDelay": 200, **self.srt_counters,
            }]}
        if endpoint == "/v3/rtmp/conns/list":
            return {"items": [{"id": "rtmp-1", "inboundBytes": self.rtmp_bytes}]}
        return super().get_json(endpoint, params)


class StreamFieldContractTests(CollectorTestCase):
    """Named path fields: names, types, units, and what absence means."""

    client_class = PublisherClient

    def assert_contract_types(self, entry, contract):
        for name, expected in contract.items():
            with self.subTest(field=name):
                value = field(entry, name)
                self.assertIsNot(value, MISSING)
                self.assertIsInstance(value, expected)
                # bool is an int in Python but not a number in JSON.
                self.assertEqual(isinstance(value, bool), expected is bool)

    def test_running_srt_path_carries_every_named_field(self):
        self.collect(100.0)
        streams, _ = self.collect(101.0)
        cam = streams["cam"]
        self.assert_contract_types(cam, PATH_CONTRACT)
        self.assert_contract_types(cam["forwardDestinations"][0], FORWARD_CONTRACT)
        for window in ("10s", "60s"):
            self.assert_contract_types(
                cam["source"]["window_metrics"]["events"][window], EVENT_CONTRACT
            )
        self.assertIs(cam["recording"], True)
        self.assertIs(streams["studio"]["recording"], False)
        # Units: Mbit/s and milliseconds as MediaMTX reports them.
        source = cam["source"]
        self.assertEqual(source["type"], "srtConn")
        self.assertEqual(source["bitrate_mbps"], 4.81)
        self.assertEqual(source["transport_rtt_ms"], 38.46)
        self.assertEqual(source["srt_health"]["rtt_ms"], 38.46)
        self.assertEqual(source["srt_latency_ms"], 200)

    def test_calculated_rate_is_null_until_a_second_sample(self):
        streams, _ = self.collect(100.0)
        self.assertIsNone(streams["studio"]["source"]["bitrate_mbps"])
        self.client.rtmp_bytes += 1_000_000
        streams, _ = self.collect(101.0)
        # 1,000,000 bytes in one second are 8 Mbit/s.
        self.assertEqual(streams["studio"]["source"]["bitrate_mbps"], 8.0)
        self.client.rtmp_bytes = 10
        streams, _ = self.collect(102.0)
        self.assertIsNone(streams["studio"]["source"]["bitrate_mbps"])

    def test_non_srt_source_has_no_srt_fields(self):
        self.collect(100.0)
        streams, _ = self.collect(101.0)
        for name in PATH_CONTRACT:
            if "srt" in name or "rtt" in name or ".events." in name:
                with self.subTest(field=name):
                    self.assertIs(field(streams["studio"], name), MISSING)

    def test_idle_path_has_no_source_type_and_no_measured_rate(self):
        self.collect(100.0)
        streams, _ = self.collect(101.0)
        idle = streams["idle"]
        self.assertIs(idle["available"], False)
        self.assertIs(idle["online"], False)
        self.assertNotIn("onlineTime", idle)
        self.assertIsNone(idle["source"]["type"])
        self.assertIn(idle["source"]["bitrate_mbps"], (None, 0.0))
        self.assertIs(field(idle, "source.transport_rtt_ms"), MISSING)

    def test_unreachable_source_is_online_but_not_available(self):
        self.collect(100.0)
        streams, _ = self.collect(101.0)
        pull = streams["pull"]
        self.assertEqual((pull["available"], pull["online"]), (False, True))
        self.assertEqual(pull["source"]["type"], "srtSource")
        self.assertIn(pull["source"]["bitrate_mbps"], (None, 0.0))
        self.assertIs(field(pull, "source.transport_rtt_ms"), MISSING)

    def test_states_mediamtx_does_not_report_stay_missing(self):
        original = self.client.path

        def older_mediamtx(name, source, **fields):
            path = original(name, source, **fields)
            for state in ("available", "online", "onlineTime", "recording"):
                path.pop(state)
            return path

        self.client.path = older_mediamtx
        streams, _ = self.collect(100.0)
        for state in ("available", "online", "onlineTime", "recording"):
            self.assertNotIn(state, streams["cam"])

    def test_event_windows_sum_intervals_and_start_missing(self):
        def drops(streams):
            return tuple(
                field(streams["cam"], f"source.window_metrics.events.{window}.drop_packets")
                for window in ("10s", "60s")
            )

        # A cumulative counter alone says nothing about recent drops.
        streams, _ = self.collect(100.0)
        self.assertEqual(drops(streams), (MISSING, MISSING))
        self.client.srt_counters["packetsReceivedDrop"] += 3
        streams, _ = self.collect(101.0)
        self.assertEqual(drops(streams), (3, 3))
        self.client.srt_counters["packetsReceivedDrop"] += 2
        streams, _ = self.collect(105.0)
        self.assertEqual(drops(streams), (5, 5))
        # The events leave the 10 s window first; zero is a measured zero.
        streams, _ = self.collect(116.0)
        self.assertEqual(drops(streams), (0, 5))
        streams, _ = self.collect(166.0)
        self.assertEqual(drops(streams), (0, 0))
        # A new connection starts its own baseline.
        self.client.srt_id = "srt-2"
        streams, _ = self.collect(167.0)
        self.assertEqual(drops(streams), (MISSING, MISSING))

    def test_failed_details_leave_values_missing_instead_of_zero(self):
        self.client.failing_details = True
        with self.assertLogs(level="WARNING"):
            streams, meta = self.collect(100.0)
        self.assertEqual(meta["sections"]["details"]["status"], "incomplete")
        self.assertEqual(streams["cam"]["source"]["type"], "srtConn")
        for name in ("transport_rtt_ms", "srt_latency_ms", "srt_health.rtt_ms"):
            self.assertIs(field(streams["cam"], f"source.{name}"), MISSING)

    def test_rates_and_windows_continue_across_a_new_generation(self):
        self.collect(100.0)
        self.client.srt_counters["packetsReceivedDrop"] += 3
        _, before = self.collect(101.0)
        mediamtx_collector.reset_poll_cache()
        self.client.rtmp_bytes += 500_000
        streams, after = self.collect(102.0)
        self.assertNotEqual(after["generation"], before["generation"])
        self.assertIsNotNone(streams["studio"]["source"]["bitrate_mbps"])
        self.assertEqual(
            field(streams["cam"], "source.window_metrics.events.60s.drop_packets"), 3
        )


CoreTimes = namedtuple("CoreTimes", "user system idle iowait steal")
Memory = namedtuple("Memory", "total available percent used free")
Usage = namedtuple("Usage", "total used free percent")


class SystemContractTests(unittest.TestCase):
    """``system:latest``: names, types, units, validity, and null rates."""

    def setUp(self):
        self.redis = RecordingRedis()
        self.net_io = {"bytes_recv": 50_000_000, "bytes_sent": 9_000_000}
        psutil = SimpleNamespace(
            cpu_percent=lambda interval: 12.0,
            cpu_times_percent=lambda interval, percpu: [
                CoreTimes(20.0, 5.0, 60.0, 0.0, 15.0),
                CoreTimes(20.0, 5.0, 60.0, 2.0, 13.0),
            ],
            virtual_memory=lambda: Memory(16_000, 12_000, 25.0, 4_000, 8_000),
            swap_memory=lambda: Usage(0, 0, 0, 0.0),
            disk_usage=lambda path: Usage(100, 40, 60, 40.0),
            getloadavg=lambda: (0.1, 0.2, 0.3),
            sensors_temperatures=dict,
        )
        for patcher in (
            mock.patch.multiple(
                system_monitor,
                psutil=psutil,
                snapshot_store=RedisStore(self.redis),
                get_filtered_net_io=lambda: dict(self.net_io),
                get_server_ips=list,
                read_cpu_pressure=lambda: None,
                _last_net_io=dict.fromkeys(("bytes_recv", "bytes_sent", "timestamp")),
            ),
            mock.patch.object(Path, "write_text"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def collect(self, timestamp):
        with mock.patch.object(system_monitor.time, "time", return_value=timestamp):
            system_monitor.collect_and_store()
        return json.loads(self.redis.values[SYSTEM_KEY])

    def test_snapshot_carries_every_named_field(self):
        self.collect(100.0)
        self.net_io = {"bytes_recv": 67_500_000, "bytes_sent": 16_500_000}
        snapshot = self.collect(110.0)
        for name, expected in SYSTEM_CONTRACT.items():
            with self.subTest(field=name):
                value = field(snapshot, name)
                self.assertIsNot(value, MISSING)
                self.assertIsInstance(value, expected)
                self.assertNotIsInstance(value, bool)
        self.assertEqual(snapshot["timestamp"], 110.0)
        # Percent of all logical cores; steal is part of busy.
        self.assertEqual(snapshot["cpu"]["logical_cores"], 2)
        self.assertEqual(snapshot["cpu"]["busy_percent"], 39.0)
        self.assertEqual(snapshot["cpu"]["steal_percent"], 14.0)
        self.assertEqual(snapshot["cpu"]["iowait_percent"], 1.0)
        self.assertEqual(snapshot["cpu"]["hints"], ["steal"])
        self.assertEqual(snapshot["memory"]["percent"], 25.0)
        # 17.5 MB in ten seconds are 14 Mbit/s.
        self.assertEqual((snapshot["net_mbit_rx"], snapshot["net_mbit_tx"]), (14.0, 6.0))

    def test_validity_follows_the_configured_interval(self):
        self.assertEqual(self.collect(100.0)["valid_until"], 130.0)
        with mock.patch.object(system_monitor, "INTERVAL_SECONDS", 60):
            self.assertEqual(self.collect(200.0)["valid_until"], 380.0)

    def test_network_rate_is_null_without_a_comparable_sample(self):
        first = self.collect(100.0)
        self.assertEqual((first["net_mbit_rx"], first["net_mbit_tx"]), (None, None))
        # An interface disappeared: the sum shrinks, the rate is not negative.
        self.net_io = {"bytes_recv": 20_000_000, "bytes_sent": 9_500_000}
        shrunk = self.collect(110.0)
        self.assertEqual((shrunk["net_mbit_rx"], shrunk["net_mbit_tx"]), (None, None))
        self.net_io = {"bytes_recv": 21_250_000, "bytes_sent": 9_500_000}
        recovered = self.collect(120.0)
        self.assertEqual((recovered["net_mbit_rx"], recovered["net_mbit_tx"]), (1.0, 0.0))

    def test_failed_collection_leaves_the_old_state_to_expire(self):
        before = self.collect(100.0)
        with (
            mock.patch.object(
                system_monitor, "get_filtered_net_io", side_effect=OSError("no counters")
            ),
            self.assertLogs(level="ERROR"),
        ):
            after = self.collect(140.0)
        self.assertEqual(after, before)
        self.assertLess(after["valid_until"], 140.0)


class ContractDocumentationTests(CollectorTestCase):
    """The contract section names exactly the fields secured above."""

    client_class = PublisherClient

    def setUp(self):
        super().setUp()
        text = ARCHITECTURE.read_text(encoding="utf-8")
        section = text.split("\n### Redis-Vertrag für lesende Konsumenten\n", 1)[1]
        self.section = "\n#### Keys\n" + section.split("\n## ", 1)[0]

    def assert_documented(self, heading, expected):
        """Compare the first table column below a sub-heading with ``expected``."""
        block = self.section.split(f"\n#### {heading}\n", 1)[1].split("\n#### ", 1)[0]
        documented = set()
        for cell in re.findall(r"^\|(.+?)\|", block, flags=re.MULTILINE):
            documented.update(re.findall(r"`([^`]+)`", cell))
        self.assertEqual(documented, set(expected))

    def test_keys(self):
        self.assert_documented("Keys", {
            SNAPSHOT_KEY,
            META_KEY,
            stream_snapshot_freshness_key(SNAPSHOT_KEY),
            preview_paths_key(SNAPSHOT_KEY),
            SYSTEM_KEY,
        })

    def test_meta_fields(self):
        _, meta = self.collect(100.0)
        sections = {f"sections.{name}" for name in meta.pop("sections")}
        self.assert_documented("Meta-Wert", sections | set(meta))

    def test_path_and_event_fields(self):
        self.assert_documented("Pfade", PATH_CONTRACT)
        self.assert_documented("SRT-Ereignisse", EVENT_CONTRACT)

    def test_forward_fields(self):
        streams, _ = self.collect(100.0)
        transmission = streams["cam"]["forwardDestinations"][0]["transmission"]
        self.assert_documented(
            "Forward-Ziele",
            {"ok", "error", "pending", *FORWARD_CONTRACT, *transmission},
        )

    def test_system_fields(self):
        self.assert_documented("Systemstand", SYSTEM_CONTRACT)


if __name__ == "__main__":
    unittest.main()

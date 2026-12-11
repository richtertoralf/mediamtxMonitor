"""Real MediaMTX v1.21.3 responses for an RTMP publisher with video and audio (#92).

The fixture was captured from an isolated MediaMTX v1.21.3 with an FFmpeg RTMP
publisher (H264 and AAC) and one RTMP reader; the reader address was replaced
by a documentation address. The collector must report the path exactly as
MediaMTX does: available, online, with its tracks, bytes and reader.
"""

import json
import unittest
from pathlib import Path
from unittest import mock

from bin import mediamtx_collector
from bin.mediamtx_client import MediaMTXHTTPError
from bin.redis_store import RedisStore
from tests.test_redis_contract import SNAPSHOT_KEY, RecordingRedis

CAPTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "mediamtx-1.21.3-rtmp-av.json").read_text()
)


class ReplayClient:
    """Serve the captured responses; endpoints MediaMTX v1.21.3 lacks answer 404."""

    def __init__(self, responses):
        self.responses = responses

    def build_url(self, endpoint):
        return f"http://localhost:9997{endpoint}"

    def get_json(self, endpoint, params=None):
        key = endpoint + (f"?path={params['path']}" if params and "path" in params else "")
        data = self.responses.get(key)
        if data is None or "_status" in data:
            raise MediaMTXHTTPError(self.build_url(key), (data or {}).get("_status", 404))
        return data


class RtmpPublisherCaptureTests(unittest.TestCase):
    def setUp(self):
        self.redis = RecordingRedis()
        mediamtx_collector.r = self.redis
        mediamtx_collector.snapshot_store = RedisStore(self.redis)
        mediamtx_collector.reset_poll_cache()

    def collect(self, responses, timestamp):
        mediamtx_collector.mediamtx_client = ReplayClient(responses)
        with (
            mock.patch.object(Path, "write_text"),
            mock.patch.object(mediamtx_collector.time, "time", return_value=timestamp),
        ):
            mediamtx_collector.collect_and_store()
        return {entry["name"]: entry for entry in json.loads(self.redis.values[SNAPSHOT_KEY])}

    def test_active_rtmp_publisher_with_audio_is_reported_as_mediamtx_reports_it(self):
        native = CAPTURE["/v3/paths/list"]["items"][0]
        for timestamp in (100.0, 105.0):
            with self.subTest(cycle=timestamp):
                stream = self.collect(CAPTURE, timestamp)["rtmp-av"]
                self.assertIs(stream["available"], True)
                self.assertIs(stream["online"], True)
                self.assertEqual(stream["source"]["type"], "rtmpConn")
                self.assertEqual(stream["source"]["id"], native["source"]["id"])
                self.assertEqual(stream["tracks"], ["H264", "MPEG-4 Audio"])
                self.assertEqual([t["codec"] for t in stream["media"]["video"]], ["H264"])
                self.assertEqual([t["codec"] for t in stream["media"]["audio"]], ["MPEG-4 Audio"])
                self.assertEqual(stream["inboundBytes"], native["inboundBytes"])
                self.assertEqual(
                    [(reader["type"], reader["id"]) for reader in stream["readers"]],
                    [("rtmpConn", native["readers"][0]["id"])],
                )

    def test_publisher_gone_means_path_gone_as_in_mediamtx(self):
        self.collect(CAPTURE, 100.0)
        gone = {
            **CAPTURE,
            "/v3/paths/list": {"itemCount": 0, "pageCount": 0, "items": []},
            "/v3/rtmp/conns/list": {"itemCount": 0, "pageCount": 0, "items": []},
        }
        self.assertNotIn("rtmp-av", self.collect(gone, 105.0))


if __name__ == "__main__":
    unittest.main()

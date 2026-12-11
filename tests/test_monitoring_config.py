import copy
import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))

from monitoring_config import (  # noqa: E402
    API_DEFAULTS,
    BITRATE_DEFAULTS,
    COLLECTOR_DEFAULTS,
    FRONTEND_DEFAULTS,
    LOGGING_DEFAULTS,
    MONITORING_DEFAULTS,
    NODE_DEFAULTS,
    REDIS_DEFAULTS,
    SYSTEM_MONITOR_DEFAULTS,
    build_preview_base_url,
    load_monitoring_config,
    normalize_preview_base_url,
    preview_port_from_bind_address,
    resolve_api_config,
    resolve_bitrate_config,
    resolve_collector_config,
    resolve_frontend_config,
    resolve_logging_config,
    resolve_monitoring_config,
    resolve_node_config,
    resolve_redis_config,
    resolve_system_monitor_config,
)


class MonitoringConfigTests(unittest.TestCase):
    def test_complete_default_resolution(self):
        self.assertEqual(resolve_monitoring_config({}), {
            "api_base_url": MONITORING_DEFAULTS["api_base_url"],
            "webrtc_base_url": "",
            "redis": REDIS_DEFAULTS,
            "node": NODE_DEFAULTS,
            "collector": COLLECTOR_DEFAULTS,
            "bitrate": BITRATE_DEFAULTS,
            "system_monitor": SYSTEM_MONITOR_DEFAULTS,
            "api_server": API_DEFAULTS,
            "logging": LOGGING_DEFAULTS,
            "frontend": FRONTEND_DEFAULTS,
        })

    def test_partial_configuration_keeps_component_defaults(self):
        resolved = resolve_monitoring_config({
            "api_base_url": "http://media.example:9997",
            "redis": {"host": "redis.example"},
            "collector": {"interval_seconds": 7},
            "api_server": {"listen_port": 9090},
        })

        self.assertEqual(resolved["api_base_url"], "http://media.example:9997")
        self.assertEqual(resolved["redis"], {
            "host": "redis.example",
            "port": 6379,
            "namespace": "mediamtx-monitor:",
            "key": "streams:latest",
        })
        self.assertEqual(resolved["node"], {"id": "local"})
        self.assertEqual(resolved["collector"]["interval_seconds"], 7)
        self.assertEqual(
            resolved["collector"]["output_json_path"],
            "/tmp/mediamtx_streams.json",
        )
        self.assertEqual(resolved["api_server"]["listen_port"], 9090)
        self.assertEqual(resolved["api_server"]["listen_host"], "127.0.0.1")

    def test_legacy_snapshot_config_is_normalized_without_mutating_input(self):
        raw = {
            "redis": {"key": "mediamtx:streams:latest"},
            "system_monitor": {"redis_key": "mediamtx:system:latest"},
        }

        resolved = resolve_monitoring_config(raw)

        self.assertEqual(resolved["redis"]["key"], "streams:latest")
        self.assertEqual(resolved["system_monitor"]["redis_key"], "system:latest")
        self.assertEqual(raw["redis"]["key"], "mediamtx:streams:latest")
        self.assertEqual(
            raw["system_monitor"]["redis_key"], "mediamtx:system:latest"
        )

    def test_current_snapshot_config_remains_functional(self):
        resolved = resolve_monitoring_config({
            "redis": {
                "namespace": "mediamtx-monitor:",
                "key": "streams:latest",
            },
            "node": {"id": "node-a"},
            "system_monitor": {"redis_key": "system:latest"},
        })

        self.assertEqual(resolved["redis"]["namespace"], "mediamtx-monitor:")
        self.assertEqual(resolved["redis"]["key"], "streams:latest")
        self.assertEqual(resolved["node"]["id"], "node-a")
        self.assertEqual(resolved["system_monitor"]["redis_key"], "system:latest")

    def test_component_resolvers_normalize_values(self):
        config = {
            "redis": {"host": "cache", "port": "6380", "key": "streams"},
            "collector": {
                "interval_seconds": "12",
                "ignore_path_prefixes": ["internal/"],
            },
            "bitrate": {
                "min_dt": "1.25",
                "smooth_alpha": None,
                "ttl": "90",
                "ignore_loopback": False,
            },
            "system_monitor": {"interval_seconds": "15"},
            "api_server": {"listen_port": "8081"},
            "frontend": {
                "snapshot_refresh_ms": "1000",
                "streamlist_refresh_ms": "3000",
            },
            "logging": {"level": "DEBUG"},
        }

        self.assertEqual(resolve_redis_config(config)["port"], 6380)
        self.assertEqual(resolve_node_config(config), {"id": "local"})
        self.assertEqual(resolve_collector_config(config)["interval_seconds"], 12)
        self.assertEqual(resolve_bitrate_config(config), {
            "min_dt": 1.25,
            "smooth_alpha": None,
            "smooth_reference_seconds": 5.0,
            "ttl": 90,
            "ignore_loopback": False,
        })
        self.assertEqual(
            resolve_system_monitor_config(config)["interval_seconds"], 15
        )
        self.assertEqual(resolve_api_config(config)["listen_port"], 8081)
        # A configuration without inactive_card_timeout_seconds gets six minutes (#95).
        self.assertEqual(resolve_frontend_config(config), {
            "snapshot_refresh_ms": 1000,
            "streamlist_refresh_ms": 3000,
            "inactive_card_timeout_seconds": 360,
        })
        self.assertEqual(resolve_logging_config(config)["level"], "DEBUG")

    def test_inactive_card_timeout_accepts_zero_and_other_values(self):
        for configured, expected in ((0, 0), ("90", 90), (600, 600)):
            with self.subTest(configured=configured):
                resolved = resolve_frontend_config({
                    "frontend": {"inactive_card_timeout_seconds": configured}
                })
                self.assertEqual(resolved["inactive_card_timeout_seconds"], expected)
        self.assertEqual(
            resolve_frontend_config({})["inactive_card_timeout_seconds"], 360
        )

    def test_namespace_is_trimmed_and_has_exactly_one_trailing_colon(self):
        cases = {
            " mediamtx-monitor ": "mediamtx-monitor:",
            "mediamtx-monitor:": "mediamtx-monitor:",
            "mediamtx-monitor::::": "mediamtx-monitor:",
        }
        for configured, expected in cases.items():
            with self.subTest(configured=configured):
                resolved = resolve_redis_config({
                    "redis": {"namespace": configured}
                })
                self.assertEqual(resolved["namespace"], expected)

    def test_explicit_invalid_namespace_is_rejected(self):
        for namespace in ("", "   ", ":", ":::", None, 42):
            with self.subTest(namespace=namespace):
                with self.assertRaisesRegex(ValueError, "redis.namespace"):
                    resolve_redis_config({"redis": {"namespace": namespace}})

    def test_node_id_default_validation_and_normalization(self):
        self.assertEqual(resolve_node_config({}), {"id": "local"})
        self.assertEqual(resolve_node_config({"node": {}}), {"id": "local"})
        for node_id in (
            "local",
            "node-a",
            "monitor-host",
            "cloud01",
            "backup_01",
            "node.example",
        ):
            with self.subTest(node_id=node_id):
                self.assertEqual(
                    resolve_node_config({"node": {"id": f" {node_id} "}}),
                    {"id": node_id},
                )

    def test_explicit_invalid_node_id_is_rejected(self):
        for node_id in ("", "   ", "node:a", "node a", "node/a", None, 42):
            with self.subTest(node_id=node_id):
                with self.assertRaisesRegex(ValueError, "node.id"):
                    resolve_node_config({"node": {"id": node_id}})

    def test_invalid_optional_blocks_fall_back_to_defaults(self):
        config = {
            "redis": [],
            "collector": "invalid",
            "bitrate": 42,
            "system_monitor": None,
            "api_server": [],
            "logging": "invalid",
            "frontend": 3.14,
        }
        resolved = resolve_monitoring_config(config)

        self.assertEqual(resolved["redis"], REDIS_DEFAULTS)
        self.assertEqual(resolved["collector"], COLLECTOR_DEFAULTS)
        self.assertEqual(resolved["bitrate"], BITRATE_DEFAULTS)
        self.assertEqual(resolved["system_monitor"], SYSTEM_MONITOR_DEFAULTS)
        self.assertEqual(resolved["api_server"], API_DEFAULTS)
        self.assertEqual(resolved["logging"], LOGGING_DEFAULTS)
        self.assertEqual(resolved["frontend"], FRONTEND_DEFAULTS)

    def test_resolution_does_not_mutate_raw_configuration(self):
        raw = {
            "redis": {"port": "6380"},
            "collector": {"ignore_path_prefixes": ["private/"]},
            "bitrate": {"smooth_alpha": "0.25"},
        }
        before = copy.deepcopy(raw)

        resolved = resolve_monitoring_config(raw)
        resolved["collector"]["ignore_path_prefixes"].append("changed/")

        self.assertEqual(raw, before)

    def test_yaml_loader_returns_raw_mapping(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "collector.yaml"
            path.write_text("redis:\n  host: test-cache\n", encoding="utf-8")

            self.assertEqual(
                load_monitoring_config(path),
                {"redis": {"host": "test-cache"}},
            )

    def test_all_services_share_the_same_redis_contract(self):
        config = {
            "redis": {
                "host": "shared-cache",
                "port": 6390,
                "namespace": "custom-monitor:",
                "key": "shared:streams",
            },
            "node": {"id": "node-a"},
        }
        normalized = resolve_monitoring_config(config)

        self.assertEqual(normalized["redis"], resolve_redis_config(config))
        self.assertEqual(normalized["redis"]["host"], "shared-cache")
        self.assertEqual(normalized["redis"]["port"], 6390)
        self.assertEqual(normalized["redis"]["namespace"], "custom-monitor:")
        self.assertEqual(normalized["redis"]["key"], "shared:streams")
        self.assertEqual(normalized["node"]["id"], "node-a")


class SystemMonitorConfigTests(unittest.TestCase):
    def test_defaults_without_block(self):
        self.assertEqual(resolve_system_monitor_config({}), SYSTEM_MONITOR_DEFAULTS)

    def test_all_values_come_from_system_monitor_block(self):
        config = {"system_monitor": {
            "redis_key": "test:system:snapshot",
            "output_json_path": "/tmp/test-system.json",
            "interval_seconds": 47,
        }}
        resolved = resolve_system_monitor_config(config)
        self.assertEqual(resolved["redis_key"], "test:system:snapshot")
        self.assertEqual(resolved["output_json_path"], "/tmp/test-system.json")
        self.assertEqual(resolved["interval_seconds"], 47)

    def test_system_monitor_and_api_share_resolved_redis_key(self):
        config = {"system_monitor": {"redis_key": "test:shared:system"}}
        system_monitor_key = resolve_system_monitor_config(config)["redis_key"]
        api_key = resolve_system_monitor_config(config)["redis_key"]
        self.assertEqual(system_monitor_key, api_key)


class PreviewBaseUrlTests(unittest.TestCase):
    def test_explicit_value_is_kept_without_trailing_slash(self):
        for value, expected in (
            ("http://media.example:8889", "http://media.example:8889"),
            ("https://media.example:9443/preview/", "https://media.example:9443/preview"),
            ("  http://10.0.0.5:8889  ", "http://10.0.0.5:8889"),
        ):
            self.assertEqual(normalize_preview_base_url(value), expected)

    def test_missing_or_empty_value_stays_empty_for_later_derivation(self):
        for value in (None, "", "   "):
            self.assertEqual(normalize_preview_base_url(value), "")

    def test_invalid_value_is_a_configuration_error_without_fallback(self):
        for value in (
            "javascript:alert(1)",
            "media.example:8889",
            "https://user:secret@media.example",
            "https://media.example?token=secret",
            "https://media.example#fragment",
            8889,
        ):
            with self.assertRaises(ValueError):
                normalize_preview_base_url(value)

    def test_resolved_config_rejects_an_invalid_explicit_value(self):
        with self.assertRaises(ValueError):
            resolve_monitoring_config({"webrtc_base_url": "ftp://media.example"})

    def test_bind_addresses_contribute_only_their_port(self):
        for address, expected in (
            (":8889", "8889"),
            ("0.0.0.0:8889", "8889"),
            ("[::]:8889", "8889"),
            ("192.0.2.5:8899", "8899"),
            ("", ""),
            ("8889", ""),
            (None, ""),
        ):
            self.assertEqual(preview_port_from_bind_address(address), expected)

    def test_derived_base_uses_host_with_mediamtx_port_and_encryption(self):
        self.assertEqual(
            build_preview_base_url("10.0.0.5", ":8889", False),
            "http://10.0.0.5:8889",
        )
        self.assertEqual(
            build_preview_base_url("10.0.0.5", "0.0.0.0:9443", True),
            "https://10.0.0.5:9443",
        )
        self.assertEqual(
            build_preview_base_url("fd00::5", "[::]:8889", False),
            "http://[fd00::5]:8889",
        )

    def test_derivation_never_uses_a_bind_address_as_browser_host(self):
        for host in ("", "   ", None):
            self.assertEqual(build_preview_base_url(host, ":8889", False), "")
        self.assertEqual(build_preview_base_url("10.0.0.5", "", False), "")


if __name__ == "__main__":
    unittest.main()

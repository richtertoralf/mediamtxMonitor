#!/usr/bin/env python3
"""
MediaMTX Monitor - stream collection orchestrator.

Polls raw MediaMTX data through the client boundary, normalizes paths and
connections, enriches protocol and calculated metrics, updates short history
and lifecycle state, evaluates forward transmission evidence, and writes the
current snapshot together with its contract meta in one Redis transaction.

Does not implement Control API transport, Redis key construction, the monitoring
API or frontend, or local host-system monitoring.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
import logging
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import quote

try:
    from redis.exceptions import RedisError
except ImportError:  # Unit tests load product modules without runtime dependencies.
    class RedisError(Exception):
        pass

try:
    from .bitrate import calc_bitrate
    from .counter_metrics import counter_delta, counter_deltas
    from .connection_history import (
        HISTORY_RETENTION_SECONDS,
        HISTORY_TTL_SECONDS,
        average_rate,
        build_history_sample,
        jitter_history,
        rate_history,
        summarize_history,
    )
    from .connection_lifecycle import (
        observe_connection_groups,
        remote_host,
    )
    from .forward_transmission import TransmissionState, evaluate_transmission
    from .mediamtx_client import MediaMTXClient, MediaMTXError, MediaMTXHTTPError
    from .mediamtx_model import (
        DETAIL_ENDPOINTS,
        HLS_MUXER_ENDPOINT,
        MINIMUM_MEDIAMTX_VERSION,
        OPTIONAL_SECURE_ENDPOINTS,
        PREVIEW_PATH_PREFIX,
        STATIC_SOURCE_CONNECTION_TYPES,
        STATIC_SOURCE_ENDPOINT,
        index_details,
        is_supported_version,
        sanitize_static_source,
    )
    from .config_check import require_valid_config
    from .monitoring_config import (
        DEFAULT_CONFIG_PATH,
        VALIDITY_INTERVALS,
        load_monitoring_config,
        resolve_monitoring_config,
    )
    from .redis_keys import (
        connection_counter_key,
        connection_lifecycle_key,
        connection_history_key,
        forward_connection_key,
        forward_srt_health_key,
        hls_muxer_metric_key,
        mediamtx_started_key,
        mediamtx_version_key,
        path_metric_key,
        preview_paths_key,
        publisher_connection_key,
        publisher_srt_health_key,
        reader_connection_key,
        reader_srt_health_key,
        rtmp_frame_discard_key,
        stream_snapshot_freshness_key,
        stream_snapshot_meta_key,
    )
    from .redis_store import NamespacedRedis, RedisStore
    from .protocol_metrics import (
        RTMP_CONNECTION_TYPES,
        build_common_metrics,
        build_protocol_metrics,
        counter_fields,
    )
    from .srt_metrics import build_srt_health
    from .stream_normalizer import (
        connection_identity,
        normalize_stream,
        sanitize_forward_destinations,
    )
except ImportError:
    from bitrate import calc_bitrate
    from counter_metrics import counter_delta, counter_deltas
    from connection_history import (
        HISTORY_RETENTION_SECONDS,
        HISTORY_TTL_SECONDS,
        average_rate,
        build_history_sample,
        jitter_history,
        rate_history,
        summarize_history,
    )
    from connection_lifecycle import observe_connection_groups, remote_host
    from forward_transmission import TransmissionState, evaluate_transmission
    from mediamtx_client import MediaMTXClient, MediaMTXError, MediaMTXHTTPError
    from mediamtx_model import (
        DETAIL_ENDPOINTS,
        HLS_MUXER_ENDPOINT,
        MINIMUM_MEDIAMTX_VERSION,
        OPTIONAL_SECURE_ENDPOINTS,
        PREVIEW_PATH_PREFIX,
        STATIC_SOURCE_CONNECTION_TYPES,
        STATIC_SOURCE_ENDPOINT,
        index_details,
        is_supported_version,
        sanitize_static_source,
    )
    from config_check import require_valid_config
    from monitoring_config import (
        DEFAULT_CONFIG_PATH,
        VALIDITY_INTERVALS,
        load_monitoring_config,
        resolve_monitoring_config,
    )
    from redis_keys import (
        connection_counter_key,
        connection_lifecycle_key,
        connection_history_key,
        forward_connection_key,
        forward_srt_health_key,
        hls_muxer_metric_key,
        mediamtx_started_key,
        mediamtx_version_key,
        path_metric_key,
        preview_paths_key,
        publisher_connection_key,
        publisher_srt_health_key,
        reader_connection_key,
        reader_srt_health_key,
        rtmp_frame_discard_key,
        stream_snapshot_freshness_key,
        stream_snapshot_meta_key,
    )
    from redis_store import NamespacedRedis, RedisStore
    from protocol_metrics import (
        RTMP_CONNECTION_TYPES,
        build_common_metrics,
        build_protocol_metrics,
        counter_fields,
    )
    from srt_metrics import build_srt_health
    from stream_normalizer import (
        connection_identity,
        normalize_stream,
        sanitize_forward_destinations,
    )


config = resolve_monitoring_config({})
API_BASE = config["api_base_url"]
REDIS_CFG = config["redis"]
REDIS_HOST = REDIS_CFG["host"]
REDIS_PORT = REDIS_CFG["port"]
REDIS_KEY = REDIS_CFG["key"]
COLLECTOR_CFG = config["collector"]
JSON_OUTPUT_PATH = COLLECTOR_CFG["output_json_path"]
INTERVAL = COLLECTOR_CFG["interval_seconds"]
IGNORE_PATH_PREFIXES = COLLECTOR_CFG["ignore_path_prefixes"]
BITRATE_CFG = config["bitrate"]
BITRATE_MIN_DT = BITRATE_CFG["min_dt"]
BITRATE_SMOOTH_ALPHA: Optional[float] = BITRATE_CFG["smooth_alpha"]
BITRATE_SMOOTH_REFERENCE_SECONDS = BITRATE_CFG["smooth_reference_seconds"]
BITRATE_TTL = BITRATE_CFG["ttl"]
IGNORE_LOOPBACK = BITRATE_CFG["ignore_loopback"]
r = None
snapshot_store = None
mediamtx_client = None

# Version of the snapshot and meta contract for Redis consumers.
CONTRACT_VERSION = 1
FORWARD_LIST_ENDPOINT = "/v3/paths/forward-dests/list"
# Since MediaMTX v1.22 the path list carries counts and the readers have a
# paginated endpoint of their own; the embedded array stays for compatibility.
READER_LIST_ENDPOINT = "/v3/paths/readers/list"


@dataclass
class PollCache:
    """Small in-process cache for data that does not belong in the 1 Hz path."""

    # A new generation starts with every collector start or reconfiguration;
    # no transmission evidence crosses it. Counter state and short history
    # live in Redis and continue.
    generation: str = field(default_factory=lambda: uuid.uuid4().hex)
    sequence: int = 0
    next_forward_refresh: float = 0.0
    next_static_source_refresh: float = 0.0
    next_output_write: float = 0.0
    forward_destinations: Dict[str, Any] = field(default_factory=dict)
    forward_refreshed_at: Optional[float] = None
    forward_failed_paths: set[str] = field(default_factory=set)
    forward_transmissions: Dict[tuple[str, str], TransmissionState] = field(
        default_factory=dict
    )
    static_sources: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    lifecycle_roles_by_path: Dict[str, set[tuple[str, str]]] = field(
        default_factory=dict
    )
    lifecycle_keys_seen: set[str] = field(default_factory=set)
    # Journal state: running paths of the last snapshot (None before the first),
    # time of the last written snapshot and whether its expiry was logged.
    running_paths: Optional[set[str]] = None
    snapshot_collected_at: Optional[float] = None
    snapshot_expiry_logged: bool = False


poll_cache = PollCache()

def reset_poll_cache() -> None:
    """Reset slow-path state, primarily for runtime reconfiguration and tests."""
    global poll_cache
    poll_cache = PollCache()


def configure_runtime(raw_config: Dict[str, Any]) -> None:
    """Apply normalized collector settings and reset cadence state."""
    global config, API_BASE, REDIS_CFG, REDIS_HOST, REDIS_PORT, REDIS_KEY
    global COLLECTOR_CFG, JSON_OUTPUT_PATH, INTERVAL, IGNORE_PATH_PREFIXES
    global BITRATE_CFG, BITRATE_MIN_DT, BITRATE_SMOOTH_ALPHA
    global BITRATE_SMOOTH_REFERENCE_SECONDS, BITRATE_TTL
    global IGNORE_LOOPBACK

    config = resolve_monitoring_config(raw_config)
    API_BASE = config["api_base_url"]
    REDIS_CFG = config["redis"]
    REDIS_HOST = REDIS_CFG["host"]
    REDIS_PORT = REDIS_CFG["port"]
    REDIS_KEY = REDIS_CFG["key"]
    COLLECTOR_CFG = config["collector"]
    JSON_OUTPUT_PATH = COLLECTOR_CFG["output_json_path"]
    INTERVAL = COLLECTOR_CFG["interval_seconds"]
    IGNORE_PATH_PREFIXES = COLLECTOR_CFG["ignore_path_prefixes"]
    BITRATE_CFG = config["bitrate"]
    BITRATE_MIN_DT = BITRATE_CFG["min_dt"]
    BITRATE_SMOOTH_ALPHA = BITRATE_CFG["smooth_alpha"]
    BITRATE_SMOOTH_REFERENCE_SECONDS = BITRATE_CFG[
        "smooth_reference_seconds"
    ]
    BITRATE_TTL = BITRATE_CFG["ttl"]
    IGNORE_LOOPBACK = BITRATE_CFG["ignore_loopback"]
    reset_poll_cache()


def initialize_runtime(config_path: Path | str = DEFAULT_CONFIG_PATH) -> None:
    """Load configuration and initialize Redis and MediaMTX clients."""
    global r, snapshot_store, mediamtx_client

    import redis

    try:
        configure_runtime(load_monitoring_config(config_path))
    except Exception as exc:
        print(f"❌ Fehler beim Laden der Konfigurationsdatei {config_path}: {exc}")
        sys.exit(1)
    try:
        raw_redis = redis.Redis(
            host=REDIS_HOST, port=REDIS_PORT, decode_responses=True
        )
        r = NamespacedRedis(raw_redis, REDIS_CFG["namespace"], config["node"]["id"])
        r.ping()
        snapshot_store = RedisStore(r)
        logging.info("🔌 Verbindung zu Redis hergestellt.")
    except Exception as exc:
        logging.error(f"❌ Verbindung zu Redis fehlgeschlagen: {exc}")
        sys.exit(1)
    mediamtx_client = MediaMTXClient(API_BASE)


def fetch(
    endpoint: str,
    params: Optional[Dict[str, str]] = None,
    *,
    required: bool = False,
    failures: Optional[set[str]] = None,
) -> Dict[str, Any]:
    """Fetch one MediaMTX endpoint under the collector failure policy.

    Optional requests degrade to an empty item list and record the endpoint
    in ``failures``. Required current-state requests propagate failures so
    they cannot replace the snapshot with empty or partially stale data.
    """
    url = mediamtx_client.build_url(endpoint)
    try:
        data = mediamtx_client.get_json(endpoint, params=params)
        if isinstance(data, dict):
            return data
        return {"items": []}
    except MediaMTXError as e:
        if (
            endpoint in OPTIONAL_SECURE_ENDPOINTS
            and isinstance(e, MediaMTXHTTPError)
            and e.status_code == 404
        ):
            return {"items": []}
        if required:
            raise
        logging.warning(f"⚠️ API-Fehler {url}: {e}")
        if failures is not None:
            failures.add(endpoint)
        return {"items": []}


def is_loopback(remote: str) -> bool:
    """Return whether a remote address uses IPv4 or IPv6 loopback."""
    if not remote:
        return False
    remote = remote.strip()
    if remote.startswith("127."):
        return True
    if remote.startswith("::1") or remote.startswith("[::1]"):
        return True
    return False


def first_available(mapping: Dict[str, Any], *field_names: str) -> Any:
    """Return the first present, non-null field without treating zero as absent."""
    for field_name in field_names:
        value = mapping.get(field_name)
        if value is not None:
            return value
    return None


def _update_connection_history(
    connection: Dict[str, Any],
    *,
    history_key: str,
    direction: str,
    timestamp: float,
    include_rate_history: bool = False,
    include_jitter_history: bool = False,
    rate_average_seconds: Optional[int] = None,
) -> None:
    """Persist optional live history without breaking the current snapshot."""
    sample = build_history_sample(
        connection,
        direction,
        timestamp,
    )
    try:
        snapshot_store.append_history_sample(
            history_key,
            sample,
            timestamp=timestamp,
            retention_seconds=HISTORY_RETENTION_SECONDS,
            ttl_seconds=HISTORY_TTL_SECONDS,
        )
        samples = snapshot_store.read_history(
            history_key,
            from_timestamp=timestamp - 60,
            to_timestamp=timestamp,
        )
        summary = summarize_history(samples, timestamp)
        if summary:
            connection["window_metrics"] = summary
        if include_rate_history:
            connection["rate_history"] = rate_history(samples, direction)
        if include_jitter_history:
            connection["jitter_history"] = jitter_history(samples)
        if rate_average_seconds is not None:
            average = average_rate(
                samples,
                direction,
                timestamp,
                rate_average_seconds,
            )
            if average is not None:
                connection.setdefault("rate_metrics", {})[
                    f"{rate_average_seconds}s"
                ] = average
    except (RedisError, ConnectionError, TimeoutError, TypeError, ValueError) as exc:
        logging.warning("Kurzzeithistorie konnte nicht geschrieben werden: %s", exc)


# Forward destination types mapped to the connection type with equal metrics.
FORWARD_CONNECTION_TYPES = {
    "srt": "srtConn",
    "rtsp": "rtspSession",
    "webRTC": "webRTCSession",
    "rtmp": "rtmpConn",
    "moq": "moqSession",
}


def _enrich_forward_destination(
    path: str, destination: Dict[str, Any], timestamp: float
) -> Dict[str, Any]:
    """Attach rate and native transport metrics to one sanitized destination.

    The native ``id`` is the identity. Since MediaMTX v1.21.3 a kept
    destination keeps its id when the configuration changes, while its
    ``pos`` follows the new configuration order.
    """
    forward_id = destination.get("id")
    connection_type = FORWARD_CONNECTION_TYPES.get(destination.get("type"))
    if not forward_id or connection_type is None:
        return destination
    details = destination.get("details", {}) or {}
    key = forward_connection_key(path, str(forward_id))
    destination["connection_type"] = connection_type

    calculated = None
    if destination.get("outboundBytes") is not None:
        calculated = calc_bitrate(
            r,
            key=key,
            bytes_now=int(destination["outboundBytes"]),
            now=timestamp,
            min_dt=BITRATE_MIN_DT,
            smooth_alpha=BITRATE_SMOOTH_ALPHA,
            smooth_reference_seconds=BITRATE_SMOOTH_REFERENCE_SECONDS,
            ttl=BITRATE_TTL,
        )
    native = details.get("mbpsSendRate")
    destination["bitrate_mbps"] = (
        round(float(native), 2) if native is not None else calculated
    )

    if connection_type == "srtConn":
        if details.get("msRTT") is not None:
            destination["transport_rtt_ms"] = round(float(details["msRTT"]), 2)
        if details.get("msSendTsbPdDelay") is not None:
            destination["srt_latency_ms"] = details["msSendTsbPdDelay"]
        destination["srt_health"] = build_srt_health(
            r,
            key=forward_srt_health_key(path, str(forward_id)),
            details=details,
            direction="reader",
            ttl=BITRATE_TTL,
            transport_rtt_ms=destination.get("transport_rtt_ms"),
        )
    else:
        _enrich_protocol_metrics(
            destination,
            connection_type=connection_type,
            details=details,
            direction="reader",
            connection_key=key,
        )
    _update_connection_history(
        destination,
        history_key=connection_history_key(key),
        direction="reader",
        timestamp=timestamp,
    )
    destination.pop("frame_discard_delta", None)
    return destination


def _enrich_protocol_metrics(
    connection: Dict[str, Any],
    *,
    connection_type: Optional[str],
    details: Dict[str, Any],
    direction: str,
    connection_key: str,
) -> None:
    """Attach normalized non-SRT metrics from connection-local API fields."""
    if connection_type == "srtConn":
        return
    fields = counter_fields(connection_type, direction)
    if connection_type in RTMP_CONNECTION_TYPES and direction == "reader":
        discard = counter_delta(
            r,
            key=rtmp_frame_discard_key(connection_key),
            value=details.get("outboundFramesDiscarded"),
            ttl=BITRATE_TTL,
        )
        deltas = {} if discard is None else {"frame_discard": discard}
        if discard is not None:
            connection["frame_discard_delta"] = discard
    else:
        deltas = counter_deltas(
            r,
            base_key=connection_counter_key(connection_key),
            details=details,
            fields=fields,
            ttl=BITRATE_TTL,
        )
    metrics = build_protocol_metrics(
        connection_type,
        details,
        direction,
        deltas,
    )
    if metrics:
        connection["protocol_metrics"] = metrics
    connection["common"] = build_common_metrics(
        connection_type,
        details,
        direction,
        connection.get("bitrate_mbps"),
    )


def _observe_lifecycle(
    *,
    path: str,
    role: str,
    connection_type: str,
    groups: Dict[str, list[str]],
    timestamp: float,
) -> Dict[str, Dict[str, Any]]:
    """Observe lifecycle state without carrying IDs across collector restarts."""
    key = connection_lifecycle_key(path, role, connection_type)
    reset_baseline = key not in poll_cache.lifecycle_keys_seen
    poll_cache.lifecycle_keys_seen.add(key)
    try:
        return observe_connection_groups(
            r,
            key=key,
            current_groups=groups,
            timestamp=timestamp,
            reset_baseline=reset_baseline,
        )
    except (RedisError, ConnectionError, TimeoutError, TypeError, ValueError) as exc:
        logging.warning("Connection-Lifecycle konnte nicht geschrieben werden: %s", exc)
        return {}


def _enrich_rtmp_lifecycle(
    entry: Dict[str, Any], path: str, timestamp: float
) -> None:
    """Attach observed changes only to unambiguous RTMP connections."""
    source = entry["source"]
    current_roles: set[tuple[str, str]] = set()
    if source.get("type") in RTMP_CONNECTION_TYPES:
        current_roles.add(("publisher", source["type"]))

    readers_by_type: Dict[str, list[Dict[str, Any]]] = {}
    for reader in entry["readers"]:
        if reader.get("type") in RTMP_CONNECTION_TYPES:
            current_roles.add(("reader", reader["type"]))
            readers_by_type.setdefault(reader["type"], []).append(reader)

    known_roles = poll_cache.lifecycle_roles_by_path.setdefault(path, set())
    for role, connection_type in known_roles | current_roles:
        if role == "publisher":
            groups = {}
            if source.get("type") == connection_type and source.get("id"):
                groups["publisher"] = [str(source["id"])]
            results = _observe_lifecycle(
                path=path,
                role=role,
                connection_type=connection_type,
                groups=groups,
                timestamp=timestamp,
            )
            if groups and "publisher" in results:
                source["connection_stability"] = results["publisher"]
            continue

        readers = readers_by_type.get(connection_type, [])
        groups: Dict[str, list[str]] = {}
        entries_by_group: Dict[str, list[Dict[str, Any]]] = {}
        for reader in readers:
            host = remote_host(reader.get("details", {}).get("remoteAddr"))
            if host is None or not reader.get("id"):
                continue
            groups.setdefault(host, []).append(str(reader["id"]))
            entries_by_group.setdefault(host, []).append(reader)

        results = _observe_lifecycle(
            path=path,
            role=role,
            connection_type=connection_type,
            groups=groups,
            timestamp=timestamp,
        )
        for group_name, grouped_entries in entries_by_group.items():
            if len(grouped_entries) == 1 and group_name in results:
                grouped_entries[0]["connection_stability"] = results[group_name]

    known_roles.update(current_roles)


def native_count(path: Dict[str, Any], field: str) -> Optional[int]:
    """Return a count MediaMTX reports for a path, or None if missing or invalid.

    Counts exist since MediaMTX v1.22; an unknown count is never zero.
    """
    value = path.get(field)
    return value if type(value) is int and value >= 0 else None


def _log_path_transitions(streams: list[Dict[str, Any]]) -> None:
    """Log when a visible path starts or stops running, once per change.

    Running means MediaMTX reports the path as ``available`` and ``online``,
    the same condition the dashboard uses. The first snapshot after a start
    logs the paths already running.
    """
    running = {
        str(stream.get("name", "")): stream
        for stream in streams
        if stream.get("available") is True and stream.get("online") is True
    }
    previous = poll_cache.running_paths or set()
    for name in sorted(running.keys() - previous):
        source = running[name].get("source") or {}
        logging.info("Pfad %s bereit (Quelle %s)", name, source.get("type") or "unbekannt")
    for name in sorted(previous - running.keys()):
        logging.info("Pfad %s nicht mehr bereit", name)
    poll_cache.running_paths = set(running)


def _snapshot_window_seconds() -> float:
    """Time without a written snapshot after which the journal reports it."""
    return VALIDITY_INTERVALS * INTERVAL


def _log_snapshot_expiry(now: float) -> None:
    """Log once when no snapshot was written for longer than its validity."""
    last = poll_cache.snapshot_collected_at
    if last is None or poll_cache.snapshot_expiry_logged:
        return
    if now - last <= _snapshot_window_seconds():
        return
    poll_cache.snapshot_expiry_logged = True
    logging.warning(
        "Snapshot seit %.0f s nicht aktualisiert; Dashboard und Redis-Konsumenten "
        "sehen einen veralteten Stand.",
        now - last,
    )


def _log_snapshot_written(collected_at: float) -> None:
    """Log the end of a gap without snapshots, also one a blocked cycle caused."""
    last = poll_cache.snapshot_collected_at
    if last is not None and (
        poll_cache.snapshot_expiry_logged
        or collected_at - last > _snapshot_window_seconds()
    ):
        logging.info(
            "Snapshot wieder aktuell nach %.0f s ohne Aktualisierung.",
            collected_at - last,
        )
    poll_cache.snapshot_collected_at = collected_at
    poll_cache.snapshot_expiry_logged = False


def _forward_window_seconds() -> float:
    return VALIDITY_INTERVALS * COLLECTOR_CFG["forward_refresh_seconds"]


def _refresh_forward_destinations(
    paths: list[Dict[str, Any]],
    now: float,
    fetch_items: Callable[..., list[Any]],
) -> None:
    """Query, enrich, and evaluate the forward destinations of every path.

    A failed query leaves the path without destinations and marks it failed,
    so consumers can tell it from an authoritatively empty list. Its
    transmission state is kept for the comparison after the next success.
    A path whose current path entry reports ``forwardDestCount`` 0 is not
    queried: its list is authoritatively empty and its state ends.
    """
    destinations_by_path: Dict[str, list[Dict[str, Any]]] = {}
    failed: set[str] = set()
    transmissions: Dict[tuple[str, str], TransmissionState] = {}
    for path in paths:
        name = str(path.get("name", ""))
        if native_count(path, "forwardDestCount") == 0:
            destinations_by_path[name] = []
            continue
        try:
            raw = fetch_items(
                FORWARD_LIST_ENDPOINT, params={"path": name}, required=True
            )
        except MediaMTXError as exc:
            logging.warning(
                "Forward-Ziele von %s konnten nicht gelesen werden: %s", name, exc
            )
            destinations_by_path[name] = []
            failed.add(name)
            transmissions.update({
                key: state
                for key, state in poll_cache.forward_transmissions.items()
                if key[0] == name
            })
            continue
        destinations = []
        for destination in sanitize_forward_destinations(raw):
            destination = _enrich_forward_destination(name, destination, now)
            if destination.get("id"):
                key = (name, str(destination["id"]))
                state = evaluate_transmission(
                    poll_cache.forward_transmissions.get(key),
                    destination,
                    now,
                    _forward_window_seconds(),
                )
                transmissions[key] = state
                destination["transmission"] = state.as_snapshot()
            destinations.append(destination)
        destinations_by_path[name] = destinations
    poll_cache.forward_destinations = destinations_by_path
    poll_cache.forward_failed_paths = failed
    poll_cache.forward_transmissions = transmissions
    poll_cache.forward_refreshed_at = now
    poll_cache.next_forward_refresh = now + COLLECTOR_CFG["forward_refresh_seconds"]


def _forward_observation(path: str) -> Dict[str, Any]:
    """Describe whether the cached forward list of one path is authoritative."""
    refreshed_at = poll_cache.forward_refreshed_at
    if path in poll_cache.forward_failed_paths:
        status = "error"
    elif refreshed_at is None or path not in poll_cache.forward_destinations:
        status = "pending"
    else:
        return {
            "status": "ok",
            "measured_at": refreshed_at,
            "valid_until": refreshed_at + _forward_window_seconds(),
        }
    return {"status": status, "measured_at": None, "valid_until": None}


def _snapshot_meta(
    *,
    now: float,
    collected_at: float,
    path_names: list[str],
    detail_failures: set[str],
    mediamtx_version: Any,
    mediamtx_started: Any,
) -> Dict[str, Any]:
    """Build the contract, generation, and per-section freshness of a snapshot."""
    valid_until = now + VALIDITY_INTERVALS * INTERVAL
    refreshed_at = poll_cache.forward_refreshed_at
    forwards_complete = all(
        _forward_observation(name)["status"] == "ok" for name in path_names
    )
    return {
        "contract_version": CONTRACT_VERSION,
        "node_id": config["node"]["id"],
        "generation": poll_cache.generation,
        "sequence": poll_cache.sequence,
        "collected_at": collected_at,
        "valid_until": valid_until,
        "mediamtx": {"version": mediamtx_version, "started": mediamtx_started},
        "sections": {
            "paths": {
                "status": "ok",
                "measured_at": now,
                "valid_until": valid_until,
            },
            "details": {
                "status": "incomplete" if detail_failures else "ok",
                "measured_at": now,
                "valid_until": valid_until,
                "failed": sorted(detail_failures),
            },
            "forwards": {
                "status": "ok" if forwards_complete else "incomplete",
                "measured_at": refreshed_at,
                "valid_until": (
                    refreshed_at + _forward_window_seconds()
                    if refreshed_at is not None else None
                ),
            },
        },
    }


def collect_and_store() -> Dict[str, float]:
    """Collect, enrich, and persist one current MediaMTX monitoring snapshot."""
    cycle_started = time.perf_counter()
    metrics = {
        "api_duration_ms": 0.0,
        "api_request_count": 0.0,
        "history_duration_ms": 0.0,
        "redis_snapshot_duration_ms": 0.0,
    }

    def cycle_fetch(
        endpoint: str,
        params: Optional[Dict[str, str]] = None,
        *,
        required: bool = False,
        failures: Optional[set[str]] = None,
    ) -> Dict[str, Any]:
        started = time.perf_counter()
        try:
            return fetch(
                endpoint, params=params, required=required, failures=failures
            )
        finally:
            metrics["api_duration_ms"] += (
                time.perf_counter() - started
            ) * 1000
            metrics["api_request_count"] += 1

    def cycle_fetch_items(
        endpoint: str,
        params: Optional[Dict[str, str]] = None,
        *,
        required: bool = False,
        failures: Optional[set[str]] = None,
    ) -> list[Any]:
        """Return all items of a list endpoint; MediaMTX pages after 100 items.

        Further pages are requested only when ``pageCount`` reports them.
        """
        data = cycle_fetch(endpoint, params, required=required, failures=failures)
        items = list(data.get("items") or [])
        page_count = data.get("pageCount")
        if type(page_count) is int:
            for page in range(1, page_count):
                items.extend(cycle_fetch(
                    endpoint,
                    {**(params or {}), "page": str(page)},
                    required=required,
                    failures=failures,
                ).get("items") or [])
        return items

    now = time.time()
    _log_snapshot_expiry(now)
    try:
        info = cycle_fetch("/v3/info", required=True)
    except MediaMTXError as exc:
        logging.warning("MediaMTX-Servermetadaten konnten nicht gelesen werden: %s", exc)
        metrics["cycle_duration_ms"] = (time.perf_counter() - cycle_started) * 1000
        return metrics
    mediamtx_version = info.get("version")
    mediamtx_started = info.get("started")
    try:
        snapshot_store.write_snapshot(mediamtx_version_key(REDIS_KEY), mediamtx_version)
        snapshot_store.write_snapshot(mediamtx_started_key(REDIS_KEY), mediamtx_started)
    except Exception as exc:
        logging.warning("MediaMTX-Servermetadaten konnten nicht gespeichert werden: %s", exc)
    if not is_supported_version(mediamtx_version):
        required = ".".join(str(part) for part in MINIMUM_MEDIAMTX_VERSION)
        shown_version = mediamtx_version or "unbekannt"
        logging.error(
            "❌ MediaMTX %s wird nicht unterstützt; erforderlich ist v%s oder neuer.",
            shown_version,
            required,
        )
        metrics["cycle_duration_ms"] = (time.perf_counter() - cycle_started) * 1000
        return metrics

    try:
        paths = cycle_fetch_items("/v3/paths/list", required=True)
    except MediaMTXError as exc:
        logging.warning("MediaMTX-Paths konnten nicht gelesen werden: %s", exc)
        metrics["cycle_duration_ms"] = (
            time.perf_counter() - cycle_started
        ) * 1000
        return metrics
    # Paths can shift between page requests; keep the first occurrence only.
    seen_names: set[str] = set()
    unique_paths = []
    for path in paths:
        name = str(path.get("name", "")) if isinstance(path, dict) else None
        if name is None or name in seen_names:
            continue
        seen_names.add(name)
        unique_paths.append(path)
    paths = unique_paths
    # MediaMTX lists a regex preview path only while a browser reads it, so
    # each listed path is one running or starting preview transcoder.
    preview_count = sum(
        1 for name in seen_names if name.startswith(PREVIEW_PATH_PREFIX)
    )
    visible_paths = [
        path
        for path in paths
        if not any(
            str(path.get("name", "")).startswith(prefix)
            for prefix in IGNORE_PATH_PREFIXES
        )
    ]
    detail_failures: set[str] = set()
    for path in visible_paths:
        reader_count = native_count(path, "readerCount")
        readers = path.get("readers")
        if not reader_count or (
            isinstance(readers, list) and len(readers) >= reader_count
        ):
            continue
        # The deprecated embedded array is missing or incomplete; a failed
        # replacement query keeps what the path list delivered.
        reader_failures: set[str] = set()
        listed = cycle_fetch_items(
            READER_LIST_ENDPOINT,
            {"path": str(path.get("name", ""))},
            failures=reader_failures,
        )
        if reader_failures:
            detail_failures |= reader_failures
        else:
            path["readers"] = listed
    active_types = {
        connection.get("type")
        for path in visible_paths
        for connection in [
            path.get("source", {}) or {},
            *((path.get("readers", []) or [])),
        ]
        if connection.get("type") in DETAIL_ENDPOINTS
    }
    details = index_details({
        obj_type: cycle_fetch_items(
            DETAIL_ENDPOINTS[obj_type], failures=detail_failures
        )
        for obj_type in DETAIL_ENDPOINTS
        if obj_type in active_types
    })
    hls_muxers = {}
    if "hlsSession" in active_types:
        hls_muxers = {
            str(item.get("path")): item
            for item in cycle_fetch_items(
                HLS_MUXER_ENDPOINT, failures=detail_failures
            )
            if isinstance(item, dict) and item.get("path") is not None
        }

    if now >= poll_cache.next_forward_refresh:
        # Rates need the refresh interval; between refreshes the cache stays
        # and keeps its own measurement time.
        _refresh_forward_destinations(visible_paths, now, cycle_fetch_items)

    if now >= poll_cache.next_static_source_refresh:
        # MediaMTX has no list of static sources; ask only paths that pull.
        static_sources = {}
        for path in visible_paths:
            if (path.get("source") or {}).get("type") not in STATIC_SOURCE_CONNECTION_TYPES:
                continue
            name = str(path.get("name", ""))
            static_details = sanitize_static_source(cycle_fetch(
                STATIC_SOURCE_ENDPOINT + quote(name, safe="/")
            ))
            if static_details:
                static_sources[name] = static_details
        poll_cache.static_sources = static_sources
        poll_cache.next_static_source_refresh = (
            now + COLLECTOR_CFG["static_source_refresh_seconds"]
        )

    aggregated = []
    for path in visible_paths:
        name: str = path.get("name", "")
        forward_destinations = poll_cache.forward_destinations.get(name, [])
        entry = normalize_stream(
            path,
            details,
            mediamtx_version,
            forward_destinations,
        )
        entry["forward_observation"] = _forward_observation(name)
        source = entry["source"]
        src_type: Optional[str] = source["type"]
        if src_type in STATIC_SOURCE_CONNECTION_TYPES:
            source["details"] = dict(poll_cache.static_sources.get(name, {}))
            if STATIC_SOURCE_CONNECTION_TYPES[src_type]:
                source["connection_type"] = STATIC_SOURCE_CONNECTION_TYPES[src_type]
        # Static sources reuse the metrics of the equivalent connection type.
        metric_type: Optional[str] = source.get("connection_type") or src_type
        src_details = source["details"]
        normalized_readers = entry["readers"]
        entry["readers"] = []

        path_state_key = path_metric_key(
            name,
            f"{source.get('type')}:{source.get('id')}"
            if source.get("type") and source.get("id") else None,
        )

        path_delta = counter_delta(
            r,
            key=f"{path_state_key}:inboundFramesInError",
            value=path.get("inboundFramesInError"),
            ttl=BITRATE_TTL,
        )
        path_metrics: Dict[str, Any] = {"scope": "path"}
        if path_delta is not None:
            path_metrics["protocol_metrics"] = {
                "family": "path",
                "counter_deltas": {"frame_error": path_delta},
            }
        _update_connection_history(
            path_metrics,
            history_key=connection_history_key(path_state_key),
            direction="publisher",
            timestamp=now,
        )
        if path_metrics.get("window_metrics"):
            entry["path_metrics"] = path_metrics

        hls_muxer = hls_muxers.get(name)
        if hls_muxer:
            muxer_state_key = hls_muxer_metric_key(name, hls_muxer.get("created"))
            mux_delta = counter_delta(
                r,
                key=f"{muxer_state_key}:outboundFramesDiscarded",
                value=hls_muxer.get("outboundFramesDiscarded"),
                ttl=BITRATE_TTL,
            )
            mux_entry: Dict[str, Any] = {
                "scope": "hls_muxer",
                "path": name,
                "created": hls_muxer.get("created"),
                "lastRequest": hls_muxer.get("lastRequest"),
                "outboundBytes": hls_muxer.get("outboundBytes"),
            }
            if mux_delta is not None:
                mux_entry["protocol_metrics"] = {
                    "family": "hls",
                    "counter_deltas": {"mux_discard": mux_delta},
                }
            _update_connection_history(
                mux_entry,
                history_key=connection_history_key(muxer_state_key),
                direction="reader",
                timestamp=now,
            )
            entry["hls_muxer"] = mux_entry

        # Prefer the native SRT receive rate over a byte-counter estimate.
        api_rx_mbps = src_details.get("mbpsReceiveRate")
        # Detail counters preserve connection scope; the path counter is a fallback.
        pub_bytes_value = None
        # Cached static-source counters age between refreshes; the path
        # counter is current in every cycle.
        if src_type not in STATIC_SOURCE_CONNECTION_TYPES:
            pub_bytes_value = first_available(src_details, "inboundBytes")
            if pub_bytes_value is None and metric_type == "srtConn":
                pub_bytes_value = first_available(src_details, "bytesReceived")
        if pub_bytes_value is None:
            pub_bytes_value = entry.get("inboundBytes")

        pub_identity = connection_identity(source)
        pub_key = publisher_connection_key(
            name,
            src_type,
            pub_identity,
        )
        pub_calc_mbps = None
        if pub_bytes_value is not None:
            pub_calc_mbps = calc_bitrate(
                r,
                key=pub_key,
                bytes_now=int(pub_bytes_value),
                now=now,
                min_dt=BITRATE_MIN_DT,
                smooth_alpha=BITRATE_SMOOTH_ALPHA,
                smooth_reference_seconds=BITRATE_SMOOTH_REFERENCE_SECONDS,
                ttl=BITRATE_TTL,
            )

        if api_rx_mbps is not None:
            entry["source"]["bitrate_mbps"] = round(float(api_rx_mbps), 2)
        else:
            entry["source"]["bitrate_mbps"] = pub_calc_mbps

        # SRT transport RTT is provided natively by MediaMTX.
        if metric_type == "srtConn" and src_details.get("msRTT") is not None:
            entry["source"]["transport_rtt_ms"] = round(
                float(src_details["msRTT"]), 2
            )

        if metric_type == "srtConn":
            if src_details.get("msReceiveTsbPdDelay") is not None:
                entry["source"]["srt_latency_ms"] = src_details[
                    "msReceiveTsbPdDelay"
                ]
            entry["source"]["srt_health"] = build_srt_health(
                r,
                key=publisher_srt_health_key(
                    name,
                    src_type,
                    pub_identity,
                ),
                details=src_details,
                direction="publisher",
                ttl=BITRATE_TTL,
                transport_rtt_ms=entry["source"].get("transport_rtt_ms"),
            )
        else:
            _enrich_protocol_metrics(
                entry["source"],
                connection_type=metric_type,
                details=src_details,
                direction="publisher",
                connection_key=pub_key,
            )

        if src_type:
            history_started = time.perf_counter()
            _update_connection_history(
                entry["source"],
                history_key=connection_history_key(pub_key),
                direction="publisher",
                timestamp=now,
                include_rate_history=metric_type in RTMP_CONNECTION_TYPES,
                include_jitter_history=metric_type in {
                    "rtspSession", "rtspsSession", "webRTCSession",
                },
            )
            metrics["history_duration_ms"] += (
                time.perf_counter() - history_started
            ) * 1000

        for rd in normalized_readers:
            rtype: Optional[str] = rd["type"]
            rid: Optional[str] = rd["id"]
            rd_details = rd["details"]

            if IGNORE_LOOPBACK:
                remote = rd_details.get("remoteAddr", "")
                if is_loopback(remote):
                    continue

            # Prefer the native SRT send rate over a byte-counter estimate.
            api_tx_mbps = rd_details.get("mbpsSendRate")
            rd_bytes_value = first_available(rd_details, "outboundBytes")
            if rd_bytes_value is None and rtype == "srtConn":
                rd_bytes_value = first_available(rd_details, "bytesSent")

            reader_identity = connection_identity(rd)
            rd_key = reader_connection_key(name, rtype, reader_identity)
            rd_calc_mbps = None
            if rd_bytes_value is not None:
                rd_calc_mbps = calc_bitrate(
                    r,
                    key=rd_key,
                    bytes_now=int(rd_bytes_value),
                    now=now,
                    min_dt=BITRATE_MIN_DT,
                    smooth_alpha=BITRATE_SMOOTH_ALPHA,
                    smooth_reference_seconds=BITRATE_SMOOTH_REFERENCE_SECONDS,
                    ttl=BITRATE_TTL,
                )

            bitrate_final = (
                round(float(api_tx_mbps), 2)
                if api_tx_mbps is not None
                else rd_calc_mbps
            )

            reader_entry = {
                "type": rtype,
                "id": rid,
                "bitrate_mbps": bitrate_final,
                "details": rd_details,
            }
            if rtype == "srtConn":
                if rd_details.get("msRTT") is not None:
                    reader_entry["transport_rtt_ms"] = round(
                        float(rd_details["msRTT"]), 2
                    )
                if rd_details.get("msSendTsbPdDelay") is not None:
                    reader_entry["srt_latency_ms"] = rd_details[
                        "msSendTsbPdDelay"
                    ]
                reader_entry["srt_health"] = build_srt_health(
                    r,
                    key=reader_srt_health_key(
                        name,
                        rtype,
                        reader_identity,
                    ),
                    details=rd_details,
                    direction="reader",
                    ttl=BITRATE_TTL,
                    transport_rtt_ms=reader_entry.get("transport_rtt_ms"),
                )
            else:
                _enrich_protocol_metrics(
                    reader_entry,
                    connection_type=rtype,
                    details=rd_details,
                    direction="reader",
                    connection_key=rd_key,
                )
            history_started = time.perf_counter()
            _update_connection_history(
                reader_entry,
                history_key=connection_history_key(rd_key),
                direction="reader",
                timestamp=now,
                include_rate_history=rtype in RTMP_CONNECTION_TYPES,
                rate_average_seconds=10 if rtype == "hlsSession" else None,
            )
            metrics["history_duration_ms"] += (
                time.perf_counter() - history_started
            ) * 1000
            entry["readers"].append(reader_entry)

        _enrich_rtmp_lifecycle(entry, name, now)
        aggregated.append(entry)

    collected_at = time.time()
    poll_cache.sequence += 1
    meta = _snapshot_meta(
        now=now,
        collected_at=collected_at,
        path_names=[str(path.get("name", "")) for path in visible_paths],
        detail_failures=detail_failures,
        mediamtx_version=mediamtx_version,
        mediamtx_started=mediamtx_started,
    )
    _log_path_transitions(aggregated)
    snapshot_started = time.perf_counter()
    try:
        # One transaction keeps snapshot and meta coherent for MGET readers.
        snapshot_store.write_snapshots({
            REDIS_KEY: aggregated,
            stream_snapshot_freshness_key(REDIS_KEY): collected_at,
            preview_paths_key(REDIS_KEY): preview_count,
            stream_snapshot_meta_key(REDIS_KEY): meta,
        })
        logging.debug("%d Pfade in Redis gespeichert (Key: %s).", len(aggregated), REDIS_KEY)
        _log_snapshot_written(collected_at)
    except Exception as e:
        logging.error(f"❌ Redis-Fehler beim Schreiben von {REDIS_KEY}: {e}")
    finally:
        metrics["redis_snapshot_duration_ms"] = (
            time.perf_counter() - snapshot_started
        ) * 1000

    if now >= poll_cache.next_output_write:
        try:
            Path(JSON_OUTPUT_PATH).write_text(
                json.dumps(aggregated, indent=2), encoding="utf-8"
            )
            poll_cache.next_output_write = (
                now + COLLECTOR_CFG["output_refresh_seconds"]
            )
            logging.debug("JSON gespeichert unter %s", JSON_OUTPUT_PATH)
        except Exception as e:
            logging.error(f"❌ Fehler beim Schreiben der JSON-Datei: {e}")

    metrics["cycle_duration_ms"] = (
        time.perf_counter() - cycle_started
    ) * 1000
    logging.debug(
        "Collector cycle %.2f ms (MediaMTX %.2f ms/%d requests, "
        "history %.2f ms, snapshot Redis %.2f ms)",
        metrics["cycle_duration_ms"],
        metrics["api_duration_ms"],
        int(metrics["api_request_count"]),
        metrics["history_duration_ms"],
        metrics["redis_snapshot_duration_ms"],
    )
    return metrics


def _run_interval_loop(job: Callable[[], None], interval_seconds: float) -> None:
    """Run a fixed-cadence job while skipping intervals missed by slow work."""
    next_run = time.monotonic() + interval_seconds
    while True:
        time.sleep(max(0.0, next_run - time.monotonic()))
        try:
            job()
        except Exception:
            logging.exception("❌ Unbehandelter Fehler im Collector-Durchlauf.")

        next_run += interval_seconds
        now = time.monotonic()
        if next_run <= now:
            missed_intervals = int((now - next_run) // interval_seconds) + 1
            next_run += missed_intervals * interval_seconds


def main(run_once: bool = False) -> None:
    """Run one collection cycle or start the persistent collector loop."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    require_valid_config(DEFAULT_CONFIG_PATH)
    initialize_runtime()

    if run_once:
        collect_and_store()
        return

    logging.info("🚀 Stream-Collector gestartet.")
    try:
        _run_interval_loop(collect_and_store, INTERVAL)
    except KeyboardInterrupt:
        logging.info("🛑 Collector gestoppt.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MediaMTX Collector")
    parser.add_argument("--once", action="store_true", help="Nur einmal ausführen")
    args = parser.parse_args()
    main(run_once=args.once)

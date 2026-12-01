from __future__ import annotations

import argparse
import json
import logging
import os
import random
import time
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except Exception:  # optional dependency for local .env loading
    def load_dotenv(*args, **kwargs):
        return False

from .control import ControlSettings, InteractiveControl
from .metrics import Metrics
from .storage import Storage
from .telemetry import NodeState, generate_reading


@dataclass
class NodeRuntime:
    state: NodeState
    token: str


def load_nodes_from_env() -> list[NodeRuntime]:
    nodes = []
    token_keys = ("TB_TOKEN_NUWAKOT_NODE", "TB_TOKEN_RASUWA_NODE", "TB_TOKEN_BIDUR_NODE")
    for i in (1, 2, 3):
        token = os.getenv(token_keys[i - 1], "").strip() or os.getenv(f"TB_TOKEN_NODE{i}", "").strip()
        name = os.getenv(f"NODE{i}_NAME", f"NODE{i}").strip()
        lat = float(os.getenv(f"NODE{i}_LAT", "0"))
        lon = float(os.getenv(f"NODE{i}_LON", "0"))
        nodes.append(NodeRuntime(NodeState(node_id=name, lat=lat, lon=lon, rng=random.Random(1000 + i), phase=i * 1.7), token))
    return nodes


def setup_logging(log_path: str, console: bool = True) -> logging.Logger:
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("iot_task3")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    if console:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    return logger


def _sleep(settings: ControlSettings, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while True:
        with settings.lock:
            if settings.quit_requested:
                return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.2, remaining))


def publish_or_buffer(node: NodeRuntime, reading: dict, storage: Storage, client: TBClient | None, topic: str, logger: logging.Logger, metrics: Metrics, outage: bool) -> None:
    row_id = storage.insert_reading(node.state.node_id, node.state.seq, reading["ts"], reading)
    metrics.record_generated(1)
    stats = storage.stats()
    logger.info("[%s] stored seq=%s ts=%s buffer_unsynced=%s", node.state.node_id, node.state.seq, reading["ts"], stats["unsynced"])
    if outage or client is None or not client.connected:
        logger.warning("[%s] outage/ disconnected - buffered row_id=%s", node.state.node_id, row_id)
        return
    res = client.publish(topic, reading, qos=1)
    if res.ok:
        storage.mark_synced([row_id])
        metrics.record_publish(res.latency_ms)
        logger.info("[%s] published seq=%s latency_ms=%.1f", node.state.node_id, node.state.seq, res.latency_ms or -1)
    else:
        logger.warning("[%s] publish failed, kept buffered: %s", node.state.node_id, res.reason)


def flush_buffer(storage: Storage, client: TBClient, topic: str, logger: logging.Logger, metrics: Metrics, batch_size: int) -> None:
    while client.connected:
        batch = storage.get_unsynced(limit=batch_size)
        if not batch:
            return
        before = storage.stats()["unsynced"]
        t0 = time.perf_counter()
        payload = [json.loads(r["payload_json"]) for r in batch]
        res = client.publish(topic, payload, qos=1)
        if not res.ok:
            logger.warning("flush batch failed (%s), will retry later", res.reason)
            return
        ids = [r["id"] for r in batch]
        marked = storage.mark_synced(ids)
        metrics.record_publish(res.latency_ms, marked)
        dt = time.perf_counter() - t0
        metrics.record_flush(marked, dt, before)
        logger.info("flushed batch rows=%s duration_s=%.2f throughput_rows_s=%.2f remaining=%s", marked, dt, (marked / dt if dt else 0), storage.stats()["unsynced"])


def run(args) -> int:
    load_dotenv()
    logger = setup_logging(args.log_path, console=not args.interactive)
    storage = Storage(args.db_path, args.schema_path, max_rows=args.max_rows, eviction_policy=args.eviction_policy)
    metrics = Metrics(out_dir=str(Path(args.log_path).parent))
    nodes = load_nodes_from_env()
    for n in nodes:
        if not n.token and not args.dry_run:
            logger.error("Missing token for %s (env TB_TOKEN_*_NODE)", n.state.node_id)
            return 2

    topic = os.getenv("TB_TOPIC", "v1/devices/me/telemetry")
    host = os.getenv("TB_HOST", "eu.thingsboard.cloud")
    port = int(os.getenv("TB_PORT", "8883"))

    settings = ControlSettings(
        interval=args.interval,
        backoff_min=args.backoff_min,
        backoff_max=args.backoff_max,
        batch_size=args.batch_size,
    )
    control = InteractiveControl(nodes, settings, logger) if args.interactive else None
    if control:
        control.start()

    clients: dict[str, object | None] = {}
    for n in nodes:
        if args.dry_run:
            clients[n.state.node_id] = None
        else:
            from .mqtt_client import TBClient
            c = TBClient(host, port, n.token, n.state.node_id, logger)
            c.connect()
            clients[n.state.node_id] = c

    backoff = settings.backoff_min
    next_backoff_at = 0.0
    scenario_outage = False
    outage_end = args.outage_after_s + args.outage_duration_s if args.outage_after_s >= 0 else -1

    logger.info(
        "starting simulation nodes=%s interval_s=%s dry_run=%s interactive=%s",
        [n.state.node_id for n in nodes],
        args.interval,
        args.dry_run,
        args.interactive,
    )
    start = time.time()
    try:
        while True:
            now = time.time()
            elapsed = now - start
            if args.duration_s > 0 and elapsed >= args.duration_s:
                break

            with settings.lock:
                if settings.quit_requested:
                    break
                interval = settings.interval
                paused = settings.paused
                manual_outage = settings.outage and now < settings.outage_until
                if settings.outage and now >= settings.outage_until:
                    settings.outage = False
                    settings.outage_until = 0.0
                    manual_outage = False
                    backoff = settings.backoff_min
                    next_backoff_at = 0.0
                    logger.warning("CONTROL manual outage ended")
                batch_size = settings.batch_size
                backoff_min = settings.backoff_min
                backoff_max = settings.backoff_max

            if args.outage_after_s >= 0 and elapsed >= args.outage_after_s and elapsed < outage_end:
                if not scenario_outage:
                    scenario_outage = True
                    logger.warning("NETWORK OUTAGE simulated - publishing disabled, buffering continues")
            elif scenario_outage and elapsed >= outage_end:
                scenario_outage = False
                backoff = backoff_min
                next_backoff_at = 0.0
                logger.warning("NETWORK RESTORED simulated - reconnect/replay starting")

            outage = scenario_outage or manual_outage

            if args.intrusion_after_s >= 0 and elapsed >= args.intrusion_after_s:
                with settings.lock:
                    for n in nodes:
                        if not n.state.intrusion_active and n.state.intrusion_start_ms is None:
                            n.state.intrusion_active = True
                            n.state.intrusion_start_ms = int(time.time() * 1000)
                            logger.warning("[%s] intrusion scenario triggered", n.state.node_id)

            if not outage and not args.dry_run:
                for n in nodes:
                    c = clients[n.state.node_id]
                    if c and not c.connected and now >= next_backoff_at:
                        ok = c.connect(timeout_s=5)
                        if ok:
                            logger.info("reconnected %s, flushing buffer", n.state.node_id)
                            flush_buffer(storage, c, topic, logger, metrics, batch_size)
                            backoff = backoff_min
                        else:
                            logger.warning("reconnect failed for %s, backoff_s=%s", n.state.node_id, backoff)
                            next_backoff_at = now + backoff
                            backoff = min(backoff_max, backoff * 2)

            if not paused:
                ts_ms = int(time.time() * 1000)
                for n in nodes:
                    with settings.lock:
                        reading = generate_reading(n.state, ts_ms)
                    publish_or_buffer(n, reading, storage, clients[n.state.node_id], topic, logger, metrics, outage)

            if not outage and not args.dry_run:
                for n in nodes:
                    c = clients[n.state.node_id]
                    if c and c.connected:
                        flush_buffer(storage, c, topic, logger, metrics, batch_size)

            _sleep(settings, interval)
    except KeyboardInterrupt:
        logger.info("interrupted by user")
    finally:
        for c in clients.values():
            if c:
                c.disconnect()
        metrics.write_csvs()
        summary = metrics.summary()
        summary["storage"] = storage.stats()
        logger.info("SUMMARY %s", json.dumps(summary, separators=(",", ":")))
        (Path(args.log_path).parent / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        storage.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="IoT Task 3 telemetry simulator")
    p.add_argument("--interval", type=float, default=5.0)
    p.add_argument("--duration-s", type=int, default=0, help="0=run until Ctrl+C")
    p.add_argument("--intrusion-after-s", type=int, default=-1)
    p.add_argument("--outage-after-s", type=int, default=-1)
    p.add_argument("--outage-duration-s", type=int, default=60)
    p.add_argument("--batch-size", type=int, default=50)
    p.add_argument("--max-rows", type=int, default=50000)
    p.add_argument("--eviction-policy", choices=["oldest_unsynced", "drop_new"], default="oldest_unsynced")
    p.add_argument("--backoff-min", type=float, default=2.0)
    p.add_argument("--backoff-max", type=float, default=60.0)
    p.add_argument("--db-path", default=os.getenv("DB_PATH", "data/telemetry.db"))
    p.add_argument("--schema-path", default="sql/schema.sql")
    p.add_argument("--log-path", default=os.getenv("LOG_PATH", "evidence/logs/demo.log"))
    p.add_argument("--dry-run", action="store_true", help="generate/store only, no MQTT")
    p.add_argument("--interactive", action="store_true", help="live command prompt for scenario control")
    return p


if __name__ == "__main__":
    raise SystemExit(run(build_parser().parse_args()))

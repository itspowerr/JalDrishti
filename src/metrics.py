from __future__ import annotations

import csv
import statistics
from pathlib import Path


class Metrics:
    def __init__(self, out_dir: str = "evidence/logs") -> None:
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.latencies_ms: list[float] = []
        self.generated = 0
        self.synced = 0
        self.alarm_events: list[float] = []  # activation delays seconds
        self.flush_events: list[dict] = []

    def record_generated(self, n: int = 1) -> None:
        self.generated += n

    def record_publish(self, latency_ms: float | None, n: int = 1) -> None:
        self.synced += n
        if latency_ms is not None:
            self.latencies_ms.append(latency_ms)

    def record_alarm_delay(self, delay_s: float) -> None:
        self.alarm_events.append(delay_s)

    def record_flush(self, rows: int, duration_s: float, buffer_depth_before: int) -> None:
        self.flush_events.append({
            "rows": rows,
            "duration_s": duration_s,
            "rows_per_s": (rows / duration_s) if duration_s > 0 else 0,
            "buffer_depth_before": buffer_depth_before,
        })

    def summary(self) -> dict:
        lats = sorted(self.latencies_ms)
        def pct(p):
            if not lats:
                return 0
            k = (len(lats)-1) * p/100
            f = int(k)
            c = min(f+1, len(lats)-1)
            if f == c:
                return lats[f]
            return lats[f]*(c-k)+lats[c]*(k-f)
        delivery = (self.synced / self.generated * 100) if self.generated else 0
        flush_rows = sum(e["rows"] for e in self.flush_events)
        flush_time = sum(e["duration_s"] for e in self.flush_events)
        return {
            "messages_generated": self.generated,
            "messages_synced": self.synced,
            "delivery_ratio_pct": delivery,
            "latency_mean_ms": statistics.mean(lats) if lats else 0,
            "latency_median_ms": statistics.median(lats) if lats else 0,
            "latency_p95_ms": pct(95),
            "latency_max_ms": max(lats) if lats else 0,
            "alarm_delay_mean_s": statistics.mean(self.alarm_events) if self.alarm_events else 0,
            "alarm_events": len(self.alarm_events),
            "flush_rows": flush_rows,
            "flush_throughput_rows_per_s": (flush_rows/flush_time) if flush_time else 0,
            "recovery_time_s": flush_time,
        }

    def write_csvs(self) -> None:
        with (self.out_dir / "latencies.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["latency_ms"])
            for v in self.latencies_ms:
                w.writerow([v])
        with (self.out_dir / "flush_events.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["rows","duration_s","rows_per_s","buffer_depth_before"])
            w.writeheader()
            w.writerows(self.flush_events)

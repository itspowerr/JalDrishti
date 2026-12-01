from __future__ import annotations

import math
import random
from dataclasses import dataclass, field


@dataclass
class NodeState:
    node_id: str
    lat: float
    lon: float
    seq: int = 0
    intrusion_active: bool = False
    intrusion_start_ms: int | None = None
    intrusion_duration_ms: int = 45 * 60 * 1000
    flow_interrupted: bool = False
    rng: random.Random = field(default_factory=random.Random)
    base_ph: float = 7.2
    base_turbidity: float = 4.5
    base_tds: float = 180.0
    base_temp: float = 20.0
    base_flow: float = 13.0
    temp_amplitude: float = 2.5
    wobble: float = 1.0
    phase: float = 0.0


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


TURBIDITY_WQI_STANDARD_NTU = 50.0
TDS_WQI_STANDARD_PPM = 500.0
PH_WQI_IDEAL = 7.5
PH_WQI_MAX_DEVIATION = 1.0


def compute_wqi(ph: float, turbidity_ntu: float, tds_ppm: float) -> float:
    turbidity_score = _clamp(100.0 * turbidity_ntu / TURBIDITY_WQI_STANDARD_NTU, 0.0, 100.0)
    ph_score = _clamp(100.0 * abs(ph - PH_WQI_IDEAL) / PH_WQI_MAX_DEVIATION, 0.0, 100.0)
    tds_score = _clamp(100.0 * tds_ppm / TDS_WQI_STANDARD_PPM, 0.0, 100.0)
    return round(0.5 * turbidity_score + 0.3 * ph_score + 0.2 * tds_score, 2)


def intrusion_intensity(ts_ms: int, start_ms: int, duration_ms: int) -> float:
    elapsed = max(0, ts_ms - start_ms)
    if elapsed > duration_ms:
        return 0.0
    rise_ms = min(8 * 60 * 1000, duration_ms // 3)
    if elapsed <= rise_ms:
        x = elapsed / rise_ms
        return 1 - math.exp(-5 * x)
    decay_tau = max(10 * 60 * 1000, duration_ms / 2)
    return math.exp(-(elapsed - rise_ms) / decay_tau)


def generate_reading(state: NodeState, ts_ms: int) -> dict:
    state.seq += 1
    t = ts_ms / 1000.0
    diurnal = math.sin((t / 86400.0) * 2 * math.pi - math.pi / 2)
    w = state.wobble
    phase = state.phase
    temp = state.base_temp + state.temp_amplitude * diurnal + 0.8 * w * math.sin(t / 7.0 + phase) + state.rng.gauss(0, 0.15)
    flow = state.base_flow + 2.0 * math.sin(t / 900.0) + 1.0 * w * math.sin(t / 3.0 + phase) + state.rng.gauss(0, 0.2)
    turbidity = state.base_turbidity + 2.0 * w * math.sin(t / 5.0 + phase) + state.rng.gauss(0, 0.4)
    tds = state.base_tds + 8.0 * w * math.sin(t / 6.0 + phase) + state.rng.gauss(0, 3.0)
    ph = state.base_ph + 0.08 * w * math.sin(t / 4.0 + phase) + state.rng.gauss(0, 0.03)

    intensity = 0.0
    if state.intrusion_active and state.intrusion_start_ms is not None:
        intensity = intrusion_intensity(ts_ms, state.intrusion_start_ms, state.intrusion_duration_ms)
        if intensity <= 0.0 and ts_ms > state.intrusion_start_ms + state.intrusion_duration_ms:
            state.intrusion_active = False

    if intensity > 0:
        turbidity += 450.0 * intensity + state.rng.gauss(0, 8.0 * intensity)
        tds += 700.0 * intensity + state.rng.gauss(0, 10.0 * intensity)
        ph_drop = 1.4 * (1 - math.exp(-2.2 * intensity))
        ph -= ph_drop
        flow += state.rng.gauss(0, 1.5 * intensity) - 1.2 * intensity

    if state.flow_interrupted:
        flow = state.rng.gauss(0, 0.02)

    temp = _clamp(temp, min(10.0, state.base_temp - 10.0 * w), max(35.0, state.base_temp + 10.0 * w))
    flow = _clamp(flow, 0.0, max(25.0, state.base_flow + 10.0 * w))
    turbidity = _clamp(turbidity, 0.0, max(1000.0, state.base_turbidity + 100.0 * w))
    tds = _clamp(tds, 0.0, max(2000.0, state.base_tds + 200.0 * w))
    ph = _clamp(ph, 0.0, 14.0)

    return {
        "ts": ts_ms,
        "ph": round(ph, 2),
        "turbidity_ntu": round(turbidity, 1),
        "tds_ppm": round(tds),
        "wqi": compute_wqi(ph, turbidity, tds),
        "water_temp_c": round(temp, 1),
        "flow_lpm": round(flow, 1),
        "latitude": state.lat,
        "longitude": state.lon,
    }

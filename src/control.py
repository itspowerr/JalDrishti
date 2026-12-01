from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass, field

from .telemetry import NodeState


@dataclass
class ControlSettings:
    interval: float
    paused: bool = False
    outage: bool = False
    outage_until: float = 0.0
    quit_requested: bool = False
    backoff_min: float = 2.0
    backoff_max: float = 60.0
    batch_size: int = 50
    lock: threading.Lock = field(default_factory=threading.Lock)


KEY_MAP = {
    "ph": ("base_ph", 0, 14),
    "turbidity": ("base_turbidity", 0, 1000),
    "turbidity_ntu": ("base_turbidity", 0, 1000),
    "tds": ("base_tds", 0, 2000),
    "tds_ppm": ("base_tds", 0, 2000),
    "temp": ("base_temp", 0, 60),
    "temperature": ("base_temp", 0, 60),
    "water_temp_c": ("base_temp", 0, 60),
    "flow": ("base_flow", 0, 50),
    "flow_lpm": ("base_flow", 0, 50),
    "lat": ("lat", -90, 90),
    "latitude": ("lat", -90, 90),
    "lon": ("lon", -180, 180),
    "longitude": ("lon", -180, 180),
    "amplitude": ("temp_amplitude", 0, 10),
    "wobble": ("wobble", 0, 10),
}


HELP = """Commands:
  help                     show this list
  status                   show current node settings
  set <target> <key> <value>
                           persist a baseline; keys: ph, turbidity, tds, temp, flow, lat, lon, amplitude, wobble
  pulse <target> <key> <value> <secs>
                           temporary override that auto-restores after secs
  reset <target>           restore original baselines and coordinates
  intrude <target> [secs]  trigger intrusion scenario (default 2700s)
  cascade [step] [hold]    staged intrusion node 1 -> 2 -> 3, then auto-clear one by one
  cascade off              cancel staged cascade and clear intrusions
  clear <target>           clear active intrusion
  interrupt <target>       force flow to ~0 L/min
  flowon <target>          restore flow model
  outage <secs>            simulate publish outage for secs
  outage off               end outage now
  pause | resume           pause/resume reading generation
  interval <secs>          change publish interval
  batch <n>                change replay batch size
  backoff <min> <max>      change reconnect backoff bounds
  quit                     stop simulator and write metrics
Targets: 1, 2, 3, all, or a device name from .env
For the graded demo use intrude/interrupt/outage, not manual high set values.
"""


class InteractiveControl:
    def __init__(self, nodes, settings: ControlSettings, logger) -> None:
        self.nodes = nodes
        self.settings = settings
        self.log = logger
        self.timers: dict[tuple[str, str], threading.Timer] = {}
        self.defaults: dict[str, dict[str, float]] = {}
        for node in nodes:
            state = node.state
            self.defaults[state.node_id] = {
                "lat": state.lat,
                "lon": state.lon,
                "base_ph": state.base_ph,
                "base_turbidity": state.base_turbidity,
                "base_tds": state.base_tds,
                "base_temp": state.base_temp,
                "base_flow": state.base_flow,
                "temp_amplitude": state.temp_amplitude,
                "wobble": state.wobble,
            }

    def start(self) -> None:
        thread = threading.Thread(target=self._read_stdin, name="control", daemon=True)
        thread.start()

    def _read_stdin(self) -> None:
        print("JalDrishti live control ready. Type 'help' for commands.")
        print("ctrl> ", end="", flush=True)
        for raw in sys.stdin:
            line = raw.strip()
            if line:
                try:
                    self._handle(line)
                except Exception as exc:
                    print(f"error: {exc}")
            with self.settings.lock:
                if self.settings.quit_requested:
                    return
            print("ctrl> ", end="", flush=True)
        with self.settings.lock:
            self.settings.quit_requested = True

    def _targets(self, token: str) -> list[NodeState]:
        key = token.lower()
        if key in ("all", "*"):
            return [node.state for node in self.nodes]
        found = []
        for index, node in enumerate(self.nodes, 1):
            if key in (str(index), f"node{index}", node.state.node_id.lower()):
                found.append(node.state)
        if not found:
            raise ValueError("target must be 1, 2, 3, all, or a device name")
        return found

    def _number(self, raw: str, name: str, low: float, high: float) -> float:
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError(f"{name} must be a number") from exc
        if not low <= value <= high:
            raise ValueError(f"{name} must be in [{low}, {high}]")
        return value

    def _restore_value(self, timer_key: tuple[str, str], state: NodeState, field_name: str, previous: float) -> None:
        with self.settings.lock:
            setattr(state, field_name, previous)
            self.timers.pop(timer_key, None)
        message = f"auto-restored {state.node_id} {field_name}={previous:g}"
        print(message)
        self.log.info("CONTROL %s", message)

    def _cancel_cascade_timers(self) -> None:
        for key in [key for key in self.timers if key[1] in ("cascade_start", "cascade_clear")]:
            timer = self.timers.pop(key)
            timer.cancel()

    def _start_cascade_intrusion(self, state: NodeState, duration_ms: int) -> None:
        with self.settings.lock:
            state.intrusion_active = True
            state.intrusion_start_ms = int(time.time() * 1000)
            state.intrusion_duration_ms = duration_ms
            self.timers.pop((state.node_id, "cascade_start"), None)
        message = f"cascade intrusion started for {state.node_id}"
        print(message)
        self.log.warning("CONTROL %s", message)

    def _clear_cascade_intrusion(self, state: NodeState) -> None:
        with self.settings.lock:
            state.intrusion_active = False
            state.intrusion_start_ms = None
            self.timers.pop((state.node_id, "cascade_clear"), None)
        message = f"cascade intrusion cleared for {state.node_id}"
        print(message)
        self.log.info("CONTROL %s", message)

    def _handle(self, line: str) -> None:
        parts = line.split()
        command = parts[0].lower()

        if command in ("help", "h", "?"):
            print(HELP, end="")
            return

        if command in ("status", "st"):
            with self.settings.lock:
                print(f"interval={self.settings.interval:g}s paused={self.settings.paused} outage={self.settings.outage} batch={self.settings.batch_size}")
                for state in [node.state for node in self.nodes]:
                    print(
                        f"  {state.node_id} lat={state.lat:g} lon={state.lon:g} "
                        f"ph={state.base_ph:g} turbidity={state.base_turbidity:g} "
                        f"tds={state.base_tds:g} temp={state.base_temp:g} "
                        f"flow={state.base_flow:g} wobble={state.wobble:g} intrusion={state.intrusion_active} "
                        f"flow_interrupted={state.flow_interrupted} seq={state.seq}"
                    )
            return

        if command == "set":
            if len(parts) != 4:
                raise ValueError("usage: set <target> <key> <value>")
            key = parts[2].lower()
            if key not in KEY_MAP:
                raise ValueError(f"unknown key: {key}")
            field_name, low, high = KEY_MAP[key]
            value = self._number(parts[3], key, low, high)
            with self.settings.lock:
                for state in self._targets(parts[1]):
                    timer_key = (state.node_id, field_name)
                    timer = self.timers.pop(timer_key, None)
                    if timer:
                        timer.cancel()
                    setattr(state, field_name, value)
            message = f"set {parts[1]} {key}={value:g}"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command == "pulse":
            if len(parts) != 5:
                raise ValueError("usage: pulse <target> <key> <value> <secs>")
            key = parts[2].lower()
            if key not in KEY_MAP:
                raise ValueError(f"unknown key: {key}")
            field_name, low, high = KEY_MAP[key]
            value = self._number(parts[3], key, low, high)
            seconds = self._number(parts[4], "seconds", 1, 3600)
            with self.settings.lock:
                for state in self._targets(parts[1]):
                    timer_key = (state.node_id, field_name)
                    timer = self.timers.pop(timer_key, None)
                    if timer:
                        timer.cancel()
                    previous = getattr(state, field_name)
                    setattr(state, field_name, value)
                    timer = threading.Timer(seconds, self._restore_value, args=(timer_key, state, field_name, previous))
                    timer.daemon = True
                    timer.start()
                    self.timers[timer_key] = timer
            message = f"pulse {parts[1]} {key}={value:g} for {seconds:g}s"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command == "reset":
            if len(parts) != 2:
                raise ValueError("usage: reset <target>")
            with self.settings.lock:
                targets = self._targets(parts[1])
                target_ids = {state.node_id for state in targets}
                for timer_key, timer in list(self.timers.items()):
                    if timer_key[0] in target_ids:
                        timer.cancel()
                        del self.timers[timer_key]
                for state in targets:
                    for key, value in self.defaults[state.node_id].items():
                        setattr(state, key, value)
                    state.intrusion_active = False
                    state.intrusion_start_ms = None
                    state.flow_interrupted = False
            message = f"reset {parts[1]}"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command == "intrude":
            if len(parts) not in (2, 3):
                raise ValueError("usage: intrude <target> [secs]")
            seconds = self._number(parts[2], "duration", 1, 86400) if len(parts) == 3 else 2700.0
            self._cancel_cascade_timers()
            now_ms = int(time.time() * 1000)
            with self.settings.lock:
                for state in self._targets(parts[1]):
                    state.intrusion_active = True
                    state.intrusion_start_ms = now_ms
                    state.intrusion_duration_ms = int(seconds * 1000)
            message = f"intrusion triggered for {parts[1]} duration_s={seconds:g}"
            print(message)
            self.log.warning("CONTROL %s", message)
            return

        if command == "cascade":
            if len(parts) >= 2 and parts[1].lower() in ("off", "stop", "cancel"):
                self._cancel_cascade_timers()
                with self.settings.lock:
                    for node in self.nodes:
                        node.state.intrusion_active = False
                        node.state.intrusion_start_ms = None
                message = "cascade cancelled"
                print(message)
                self.log.warning("CONTROL %s", message)
                return
            if len(parts) not in (1, 2, 3):
                raise ValueError("usage: cascade [step_secs] [hold_secs] | cascade off")
            step = self._number(parts[1], "step", 1, 3600) if len(parts) >= 2 else 30.0
            hold = self._number(parts[2], "hold", 1, 86400) if len(parts) == 3 else 180.0
            states = [node.state for node in self.nodes]
            self._cancel_cascade_timers()
            clear_start = (len(states) - 1) * step + hold
            total = clear_start + (len(states) - 1) * step
            duration_ms = int((total + 10) * 1000)
            for index, state in enumerate(states):
                start_key = (state.node_id, "cascade_start")
                clear_key = (state.node_id, "cascade_clear")
                start_timer = threading.Timer(index * step, self._start_cascade_intrusion, args=(state, duration_ms))
                clear_timer = threading.Timer(clear_start + index * step, self._clear_cascade_intrusion, args=(state,))
                start_timer.daemon = True
                clear_timer.daemon = True
                self.timers[start_key] = start_timer
                self.timers[clear_key] = clear_timer
                start_timer.start()
                clear_timer.start()
            message = f"cascade scheduled step={step:g}s hold={hold:g}s order={','.join(s.node_id for s in states)}"
            print(message)
            self.log.warning("CONTROL %s", message)
            return

        if command == "clear":
            if len(parts) != 2:
                raise ValueError("usage: clear <target>")
            self._cancel_cascade_timers()
            with self.settings.lock:
                for state in self._targets(parts[1]):
                    state.intrusion_active = False
                    state.intrusion_start_ms = None
            message = f"intrusion cleared for {parts[1]}"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command == "interrupt":
            if len(parts) != 2:
                raise ValueError("usage: interrupt <target>")
            with self.settings.lock:
                for state in self._targets(parts[1]):
                    state.flow_interrupted = True
            message = f"supply interrupted for {parts[1]}"
            print(message)
            self.log.warning("CONTROL %s", message)
            return

        if command == "flowon":
            if len(parts) != 2:
                raise ValueError("usage: flowon <target>")
            with self.settings.lock:
                for state in self._targets(parts[1]):
                    state.flow_interrupted = False
            message = f"supply restored for {parts[1]}"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command == "outage":
            if len(parts) == 2 and parts[1].lower() == "off":
                with self.settings.lock:
                    self.settings.outage = False
                    self.settings.outage_until = 0.0
                message = "manual outage ended"
                self.log.warning("CONTROL %s", message)
            elif len(parts) == 2:
                seconds = self._number(parts[1], "seconds", 1, 3600)
                with self.settings.lock:
                    self.settings.outage = True
                    self.settings.outage_until = time.time() + seconds
                message = f"manual outage for {seconds:g}s"
                self.log.warning("CONTROL %s", message)
            else:
                raise ValueError("usage: outage <secs> | outage off")
            print(message)
            return

        if command == "pause":
            with self.settings.lock:
                self.settings.paused = True
            message = "generation paused"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command == "resume":
            with self.settings.lock:
                self.settings.paused = False
            message = "generation resumed"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command == "interval":
            if len(parts) != 2:
                raise ValueError("usage: interval <secs>")
            value = self._number(parts[1], "interval", 0.1, 3600)
            with self.settings.lock:
                self.settings.interval = value
            message = f"interval={value:g}s"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command == "batch":
            if len(parts) != 2:
                raise ValueError("usage: batch <n>")
            value = int(self._number(parts[1], "batch", 1, 10000))
            with self.settings.lock:
                self.settings.batch_size = value
            message = f"batch={value}"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command == "backoff":
            if len(parts) != 3:
                raise ValueError("usage: backoff <min> <max>")
            low = self._number(parts[1], "backoff_min", 0.1, 3600)
            high = self._number(parts[2], "backoff_max", low, 3600)
            with self.settings.lock:
                self.settings.backoff_min = low
                self.settings.backoff_max = high
            message = f"backoff_min={low:g}s backoff_max={high:g}s"
            print(message)
            self.log.info("CONTROL %s", message)
            return

        if command in ("quit", "exit"):
            with self.settings.lock:
                self.settings.quit_requested = True
            print("stopping...")
            return

        raise ValueError(f"unknown command: {command}")

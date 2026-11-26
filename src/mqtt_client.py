from __future__ import annotations

import json
import logging
import ssl
import time
from dataclasses import dataclass

import paho.mqtt.client as mqtt


@dataclass
class PublishResult:
    ok: bool
    reason: str = ""
    latency_ms: float | None = None


def _rc_value(reason_code) -> int:
    return int(getattr(reason_code, "value", reason_code))


class TBClient:
    def __init__(self, host: str, port: int, token: str, client_id: str, logger: logging.Logger) -> None:
        self.host = host
        self.port = port
        self.token = token
        self.client_id = client_id
        self.log = logger
        self.connected = False
        self._connect_rc: int | None = None
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, protocol=mqtt.MQTTv311)
        self.client.username_pw_set(token)
        self.client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        self.client.tls_insecure_set(False)
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        rc = _rc_value(reason_code)
        self._connect_rc = rc
        self.connected = rc == 0
        if self.connected:
            self.log.info("[%s] MQTT connected", self.client_id)
        else:
            kind = "auth" if rc in (4, 5) else "network"
            self.log.error("[%s] MQTT connect failed (%s): rc=%s", self.client_id, kind, rc)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None):
        self.connected = False
        rc = _rc_value(reason_code)
        if rc != 0:
            self.log.warning("[%s] MQTT disconnected rc=%s", self.client_id, rc)

    def connect(self, timeout_s: float = 10.0) -> bool:
        self._connect_rc = None
        try:
            self.client.connect(self.host, self.port, keepalive=60)
            self.client.loop_start()
            deadline = time.time() + timeout_s
            while time.time() < deadline:
                if self._connect_rc is not None:
                    return self.connected
                time.sleep(0.1)
            self.log.error("[%s] MQTT connect timeout", self.client_id)
            return False
        except Exception as exc:  # auth/network surfaced by exception on some setups
            msg = str(exc).lower()
            kind = "auth" if "not authorised" in msg or "authorized" in msg or "password" in msg else "network"
            self.log.error("[%s] MQTT connect exception (%s): %s", self.client_id, kind, exc)
            return False

    def disconnect(self) -> None:
        try:
            self.client.loop_stop()
            self.client.disconnect()
        except Exception:
            pass
        self.connected = False

    def publish(self, topic: str, payload: dict | list, qos: int = 1, timeout_s: float = 10.0) -> PublishResult:
        if not self.connected:
            return PublishResult(False, "not_connected")
        data = json.dumps(payload, separators=(",", ":"))
        t0 = time.perf_counter()
        try:
            info = self.client.publish(topic, data, qos=qos)
            info.wait_for_publish(timeout=timeout_s)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                return PublishResult(False, f"publish_rc={info.rc}")
            if not info.is_published():
                return PublishResult(False, "puback_timeout")
            latency_ms = (time.perf_counter() - t0) * 1000
            return PublishResult(True, "ok", latency_ms)
        except Exception as exc:
            return PublishResult(False, f"publish_exception:{exc}")

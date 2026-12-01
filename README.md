# 🌊 Jal Drishti — IoT Water Quality Monitoring Simulator

**Python 3.10+ · SQLite WAL · MQTT/TLS 8883 · ThingsBoard Cloud · Live Control Console**

Jal Drishti is a software-only IoT edge simulator for water-quality monitoring. It creates three virtual sensor nodes, writes every reading to a local SQLite store-first buffer, publishes to ThingsBoard over MQTT/TLS, and can survive network outages by replaying buffered readings in chronological order with their original timestamps.

No hardware. No Wokwi. No Arduino. Just clean, testable software. 🧪

---

## ✨ Highlights

- 🧭 **Three virtual nodes** at different GPS coordinates: `Nuwakot_Node`, `Rasuwa_Node`, `Bidur_Node`.
- 🧠 **Coupled sensor model** — contamination events raise turbidity and TDS, depress pH, and perturb flow.
- 🌡️ **Diurnal temperature cycle** plus visible live “wobble” around any value you choose.
- 💾 **SQLite WAL store-and-forward** — every reading is stored before any publish attempt.
- 📡 **QoS 1 MQTT** — rows are marked synced only after PUBACK.
- 🔁 **Outage/recovery replay** — buffered rows flush oldest-first with preserved `ts`.
- 🎮 **Interactive control terminal** — change values live, trigger intrusions, cut flow, simulate outages.
- 📊 **Measurement instrumentation** — latency, delivery ratio, flush throughput, recovery time and storage stats.

---

## 🏗️ Architecture

```text
┌────────────────────────┐
│  Live control  ctrl>   │  set / pulse / intrude / outage / quit
└───────────┬────────────┘
            │
            ▼
┌────────────────────────┐
│     simulator.py       │  scenario timeline + main loop
└───────────┬────────────┘
            │ generate_reading()
            ▼
┌────────────────────────┐
│      telemetry.py      │  pH, turbidity, TDS, temp, flow, GPS
└───────────┬────────────┘
            │
            ▼
┌────────────────────────┐        online?        ┌────────────────────┐
│      storage.py        │ ───── QoS 1 ───────▶  │   ThingsBoard      │
│  SQLite WAL + queue    │ ◀──── PUBACK ───────  │ MQTT/TLS :8883     │
└───────────┬────────────┘                       └────────────────────┘
            │ outage → keep buffering
            ▼
     replay oldest-first with original ts
```

### 🔒 Golden rule

> **The database is the source of truth.**
>
> A reading exists in SQLite before it exists in the cloud. If MQTT is down, the simulator keeps generating and buffering — it never crashes.

---

## 📁 Repository map

| Path | Purpose |
|---|---|
| `src/simulator.py` | Entry point, CLI flags, scenario loop, interactive wiring |
| `src/telemetry.py` | Sensor math, coupling model, intrusion intensity, wobble |
| `src/storage.py` | SQLite WAL schema helper, enqueue, mark-synced, replay, eviction |
| `src/mqtt_client.py` | paho-mqtt client, TLS, QoS 1, backoff, auth/network error logging |
| `src/metrics.py` | Latency, delivery, flush and recovery measurements |
| `src/control.py` | Live `ctrl>` command interpreter |
| `sql/schema.sql` | `readings` table DDL |
| `config/nodes.example.json` | Example node metadata and broker settings |
| `.env.example` | Safe token/coordinate template — copy to `.env` |
| `run_demo.sh` | macOS/Linux launcher with second log terminal 🍎 |
| `run_demo.ps1` | Windows launcher with second PowerShell log window 🪟 |
| `evidence/logs/` | Console evidence, CSVs and summary JSON |
| `thingsboard/` | Dashboard/profile exports and screenshots |
| `manuscript/` | IEEE paper source and PDF |

---

## 🔐 Secrets and tokens

Device access tokens are **never committed**. They live only in your local `.env`:

```dotenv
TB_HOST=eu.thingsboard.cloud
TB_PORT=8883

TB_TOKEN_NUWAKOT_NODE=<token for node 1>
TB_TOKEN_RASUWA_NODE=<token for node 2>
TB_TOKEN_BIDUR_NODE=<token for node 3>

NODE1_NAME=Nuwakot_Node
NODE1_LAT=27.9512
NODE1_LON=85.1478
```

The older `TB_TOKEN_NODE1/2/3` names still work as a fallback, but new setups should use the named placeholders above.

> 🧠 The token decides **which ThingsBoard device receives the telemetry**. The local `NODE*_NAME` only changes our logs/DB labels. If your dashboard still shows old device names, rename them in ThingsBoard UI — publishing is unaffected.

---

## 🚀 Quick start

### 1. Get Python

Install **Python 3.10+**. Check:

```bash
python3 --version
```

Windows:

```powershell
py -3 --version
```

### 2. Clone and enter the project

```bash
git clone https://github.com/itspowerr/JalDrishti.git
cd JalDrishti
```

### 3. Create the environment

🍎 macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

🪟 Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Then open `.env` and paste your three device access tokens. Do **not** paste tokens into chat, screenshots, or the manuscript.

---

## ▶️ Run it

### 🎮 Interactive mode — recommended for presentation

🍎 macOS / Linux:

```bash
./run_demo.sh
```

It opens a second terminal tailing `evidence/logs/demo.log`, then gives you a live `ctrl>` prompt.

🪟 Windows:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_demo.ps1
```

It opens a second PowerShell window tailing the log, then gives you the same `ctrl>` prompt.

Type `help` to see every command.

### 🧪 Dry run — no cloud needed

```bash
./run_demo.sh --dry-run --interval 1 --duration-s 20
```

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_demo.ps1 -DryRun -Interval 1 -Duration 20
```

### 🎬 Scripted 15-minute demo

```bash
./run_demo.sh --interval 5 --duration-s 900 \
  --intrusion-after-s 120 --outage-after-s 300 --outage-duration-s 120
```

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_demo.ps1 -NoInteractive `
  -Interval 5 -Duration 900 -IntrusionAfter 120 -OutageAfter 300 -OutageDuration 120
```

Timeline: 🟢 baseline → 🔴 intrusion at 2 min → ⚫ outage at 5 min → 🔵 backfill at 7 min.

---

## 🎮 Live control console

Targets can be `1`, `2`, `3`, `all`, or a device name.

```text
help
status
set all ph 9
set 3 temp 50
set 2 turbidity 80
set 1 tds 600
set all flow 20
set all wobble 4
pulse 3 temp 50 5
intrude all 300
cascade 30 180
cascade off
clear all
interrupt 2
flowon 2
outage 20
outage off
pause
resume
interval 2
batch 100
backoff 2 60
reset all
quit
```

### 🧠 `set` vs `pulse` vs `intrude`

| Command | Behaviour |
|---|---|
| `set` | Persists a baseline until you `reset` or overwrite it |
| `pulse` | Temporary override that auto-restores after N seconds |
| `intrude` | Scenario-driven contamination event with realistic ramp/decay |
| `cascade` | Staged contamination node 1 → 2 → 3, then automatic one-by-one recovery |
| `interrupt` | Supply-interruption alarm scenario: flow drops to ~0 L/min |

> 🎤 For the graded demo, prefer `intrude`, `interrupt` and `outage`. Use `set` for tuning/rehearsal.

### 📈 Values stay alive

After `set`, the chosen value becomes the **centre**, not a frozen number. Readings keep moving above and below it:

```text
ph≈9.00 → 8.77 → 9.13 → 8.98
temp≈50 → 53.5 → 55.6 → 54.2
```

Use `set all wobble 4` for larger, professor-friendly movement. Use `set all wobble 0` to freeze values flat.

---

## 🧪 What is simulated?

### 🟢 Baseline

| Key | Typical value | Unit |
|---|---:|---|
| `ph` | 7.2 | — |
| `turbidity_ntu` | 4.5 | NTU |
| `tds_ppm` | 180 | ppm |
| `wqi` | ~25 | index |
| `water_temp_c` | 20 ± diurnal | °C |
| `flow_lpm` | 13 | L/min |
| `latitude`, `longitude` | fixed per node | degrees |

### 🔴 Intrusion event

`intrusion_intensity()` ramps up over ~8 minutes, then decays over ~45 minutes. During the event:

- 🌫️ turbidity rises sharply
- 🧂 TDS rises sharply
- 🧪 pH drops non-linearly with a sensible floor
- 💧 flow is perturbed
- 📈 WQI rises from the Excellent/Good band into Warning, Major or Critical
- all effects are **coupled**, not independent random spikes

### Gradual cascade

`cascade [step] [hold]` triggers contamination on node 1, then node 2 after `step` seconds, then node 3 after another `step` seconds. After `hold` seconds, it clears them in the same order, `step` seconds apart. Defaults: `step=30`, `hold=180`. Use `cascade off` to cancel.

### ⚫ Network outage

Simulated outages pause publishing but **not generation**. SQLite keeps growing until connectivity returns, then the queue replays oldest-first with the original acquisition `ts`.

### 💧 Supply interruption

`interrupt <target>` forces flow to approximately zero for the `Supply Interruption` alarm. `flowon <target>` restores the normal flow model.

---

## 🧠 How the code works

1. **Load config** — `load_dotenv()` reads `.env`; three `NodeState` objects are created with IDs, coordinates and seeded RNGs.
2. **Generate** — every interval, `generate_reading()` produces one reading per node and computes `wqi` from turbidity (50%), pH (30%) and TDS (20%).
3. **Store first** — `Storage.insert_reading()` writes to SQLite WAL immediately.
4. **Publish or buffer** — if online and not in outage, `TBClient.publish()` sends QoS 1 to `v1/devices/me/telemetry`; on PUBACK the row is marked synced.
5. **Backoff** — failed connects retry with exponential delay between `--backoff-min` and `--backoff-max`; auth and network failures are logged differently.
6. **Replay** — `flush_buffer()` sends unsynced rows as JSON arrays with explicit `ts` values.
7. **Measure** — `metrics.py` records latency, delivery ratio, flush events and recovery timing into `evidence/logs/`.
8. **Control** — `control.py` reads `ctrl>` commands in a daemon thread and mutates node state safely under a lock.

### 🧱 Eviction

Default: `--max-rows 50000` with `oldest_unsynced` eviction. Rationale: preserving fresh evidence is more valuable than retaining stale unsynced rows forever. `drop_new` is available for comparison.

---

## 📊 Metrics produced

`evidence/logs/summary.json` includes:

- mean / median / P95 / max publish latency
- delivery ratio
- flush throughput
- recovery time
- generated vs synced counts
- storage depth and timestamp range

`latencies.csv` and `flush_events.csv` contain raw samples for plotting.

> ⚠️ Alarm activation delay currently needs to be measured from ThingsBoard alarm timestamps; the hook exists in `metrics.py` but no automatic alarm listener is wired in.

---

## ☁️ ThingsBoard setup

1. Create Device Profile **`WaterQualityNode`** with **Default** transport.
2. Create three devices and copy each access token into `.env`.
3. Add six alarm rules with hysteresis:
   - High Turbidity `>50 / <40`
   - Gross Contamination `>200 / <150`
   - pH Out of Range `<6.5 or >8.5 / 6.7–8.3`
   - High TDS `>500 / <450`
   - Supply Interruption `flow == 0 sustained / >0`
   - Node Inactive via `active` server attribute
   - WQI Water Quality Alert via `thingsboard/rule_chains/jaldrishti_wqi_rule_chain.json` (import and wire from Root → Post telemetry)
4. Keep REST/UI usage inside the 200-call budget in `thingsboard/API_LIMITS.md`.
5. Set server attribute `inactivityTimeout=120000` on each device.
6. Create dashboard alias **`AllNodes`**: filter by Device type `WaterQualityNode`, resolve as multiple entities.
7. Bind widgets to keys: `ph`, `turbidity_ntu`, `tds_ppm`, `wqi`, `water_temp_c`, `flow_lpm`, `latitude`, `longitude`.

Dashboard widgets: pH gauge, turbidity gauge, TDS gauge, multi-parameter time-series, temperature/flow chart, GIS map, alarms table, node status table. 🗺️

---

## 🧾 Evidence capture

```bash
sqlite3 data/telemetry.db \
  "SELECT synced, COUNT(*), MIN(ts_ms), MAX(ts_ms) FROM readings GROUP BY synced;"
```

Keep:

- `evidence/logs/demo.log`
- `evidence/logs/summary.json`
- `evidence/logs/latencies.csv`
- `evidence/logs/flush_events.csv`
- ThingsBoard screenshots in `thingsboard/`

---

## 🛠️ Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `MQTT connect timeout` | Broker unreachable on 8883 | Try another network or your ThingsBoard Cloud host |
| `Bad username or password` / rc 4–5 | Wrong/expired token | Re-copy the device token into `.env` |
| `Missing or empty: TB_TOKEN_*` | Placeholder not filled | Edit `.env`, do not edit code |
| Dashboard shows stale value | Widget cached / wrong node | Refresh, wait one interval, use `status` |
| Python 3.14 `find_dotenv` error | Auto-discovery on stdin | Launcher already loads `.env` by explicit path |
| Values look frozen | `wobble 0` set | Run `set all wobble 1` or `4` |

---

## ✅ Integrity notes

- 🚫 No physical hardware, Tinkercad, Wokwi or Arduino firmware.
- 🎬 Demo events come from CLI flags or `ctrl>` scenario commands, not hard-coded mid-run values.
- 🔐 `.env` is ignored by Git. Never commit tokens.
- 📝 Manuscript is separate; code is assessed independently.
- 🧑‍🤝‍🧑 Every team member must be able to explain their module live.

---

**Built for ITS67404 Assessment Task 3 — Jal Drishti 💧**

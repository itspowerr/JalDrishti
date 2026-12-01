# ThingsBoard API Call Budget

- Account host: `eu.thingsboard.cloud`
- Free-tier allowance: **200 REST/UI API calls**. Confirm the reset window in the ThingsBoard billing page and update this file if it differs.
- Telemetry path: MQTT over TLS on port `8883` to `v1/devices/me/telemetry`; do not poll telemetry with REST.
- Intended REST/UI usage: one-off device provisioning, alarm rule imports, dashboard exports, final verification.
- Warning threshold: **150** calls used.
- Stop threshold: **180** calls used; reserve **20** calls for final checks.
- Never store access tokens in this file or any tracked file. Keep tokens in `.env` only.

## Call log

| Date/time | Operation | Endpoint or UI action | Calls used | Running total | Remaining | Operator |
| --- | --- | --- | ---: | ---: | ---: | --- |
| - | Initial allowance | - | 0 | 0 | 200 | - |

## Rules

1. Use `--dry-run` for local testing; it makes no REST calls.
2. Do not run scripts that loop over REST endpoints or refresh dashboards repeatedly.
3. Batch export/download actions where the UI allows it.
4. Log every REST/UI call in the table before making the next one.
5. Stop at 180 used calls unless another group member and the supervisor approve going further.

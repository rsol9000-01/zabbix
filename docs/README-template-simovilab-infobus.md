# `simovilab-infobus` · MACDT layer I (internal API latency)

![Static Badge](https://img.shields.io/badge/Zabbix-7.4-white?logo=zabbix) ![Static Badge](https://img.shields.io/badge/file-templates%2Fsimovilab-infobus.yml-white)

Measures the latency of the infobus API from inside (agent on srv-infobus, straight to the orchestrator, without Traefik or TLS). It is the performance non-functional requirement of the project: the p95 of the last hour must stay under `{$LATENCY_CRIT_MS}`. It also receives the results of the MACDT loop (adaptive threshold `{$LATENCY_WARN_MS}` and calibration of T_base) and subtracts the external measurement of `simovilab-infobus-ext` to separate network, TLS and Traefik.

## Overview

| | |
| --- | --- |
| **File** | [`templates/simovilab-infobus.yml`](../templates/simovilab-infobus.yml) |
| **Template** | `simovilab-infobus` |
| **Linked to** | `srv-infobus`, through `ROLE_INFOBUS_TEMPLATE_*` (autoregistration metadata `docker-autoreg infobus`). It also defines `{$DB.SESSION} = infobus`, used by `simovilab-database` on the same host. |
| **Contents** | 32 items, 11 alerts, 17 macros |

## Requirements

| Requirement | Why | Where |
| --- | --- | --- |
| `infobus_probe.py` (`infobus.api`) | Master of all `infobus.api.*` items: burst of 10 next-trips requests per minute | [README](README-infobus_probe.md) |
| Agent on the infobus Docker network | The probe calls `http://orchestrator:8000` | `AGENT_DOCKER_NETWORK` in the agent `.env` |
| MACDT loop (`macdt-loop` container on srv-gestion) | Sends the trappers `macdt.*` and writes `{$LATENCY_WARN_MS}` | [README](README-macdt_loop.md) |
| `simovilab-infobus-ext` on `Zabbix-server` | The `infobus.net.*` items read it by the fixed host name `Zabbix-server` | `LOCAL_TEMPLATE_*` |

## Alert tree

An arrow goes from the alert that suppresses to the alert that is suppressed: while the upper one is open, the lower one does not open. The lower severity of a pair depends on the higher one, so only the most serious level of a problem is shown.

```mermaid
flowchart TD
  T0["L_api p95 sostenido sobre el umbral adaptativo de MACDT<br/><i>High</i>"]
  T1["La API de InfoBus no responde correctamente<br/><i>High</i>"]
  T2["L_api p95 incumple el RNF de 200 ms<br/><i>Average</i>"]
  T3["L_api p95 sobre el umbral adaptativo de MACDT<br/><i>Warning</i>"]
  T4["La sonda agota su cuota: la medicion no es valida<br/><i>Warning</i>"]
  T5["Latencia de día sin servicio sobre el umbral de MACDT (204)<br/><i>Warning</i>"]
  T0 --> T3
  T1 --> T2
  T1 --> T3
  T1 --> T0
  T4 --> T2
  T4 --> T3
  T4 --> T0
  T1 --> T5
  T4 --> T5
```

## Alerts

| Alert | Severity | Fires when | Suppressed by |
| --- | --- | --- | --- |
| L_api p95 sostenido sobre el umbral adaptativo de MACDT | High | The last-hour p95 stays above {$LATENCY_WARN_MS} for {$LATENCY_WARN_WINDOW}. The "sobre el umbral" warning depends on this one. | La API de InfoBus no responde correctamente, La sonda agota su cuota: la medicion no es valida |
| La API de InfoBus no responde correctamente | High | The next-trips burst did not answer all 200/204 (500, no connection, 429…). | — |
| L_api p95 incumple el RNF de 200 ms | Average | The last-hour p95 is above {$LATENCY_CRIT_MS} (fixed non-functional requirement). | La API de InfoBus no responde correctamente, La sonda agota su cuota: la medicion no es valida |
| El bucle MACDT no reporta: puede estar caido | Average | 5 min without data from macdt.status. | — |
| L_api p95 sobre el umbral adaptativo de MACDT | Warning | The last-hour p95 is above {$LATENCY_WARN_MS} (written by the MACDT loop). | La API de InfoBus no responde correctamente, La sonda agota su cuota: la medicion no es valida, L_api p95 sostenido sobre el umbral adaptativo de MACDT |
| Latencia de día sin servicio fuera de lo normal (204) | Warning | 10-min average above {$INFOBUS.T204.FACTOR} × the daily median. | — |
| Latencia de día sin servicio sobre el umbral de MACDT (204) | Warning | The last-hour p95 of the 204 responses is above {$LATENCY_WARN_MS}. With no service there is no N(t), so MACDT leaves the threshold at the {$LATENCY_BASE_MS} seed (idle threshold). | La API de InfoBus no responde correctamente, La sonda agota su cuota: la medicion no es valida |
| Costo de abrir la conexión fuera de lo normal | Warning | 10-min average above {$INFOBUS.SETUP.FACTOR} × the daily median and above {$INFOBUS.SETUP.MIN_MS} ms. | — |
| La sonda agota su cuota: la medicion no es valida | Warning | At least one 429 response in the cycle. | — |
| MACDT: la latencia de infobus cambió más de lo permitido | Warning | Calibration was held: the new line changes more than MACDT_CALIB_MAX_DRIFT. A person decides whether to apply it. | — |
| MACDT degradado: el umbral no se esta actualizando | Warning | The loop runs but cannot compute (stale or missing data). | — |

## Macros

Override a macro on the host to keep the change after the next import: *Data collection → Hosts → host → Macros → Inherited and host macros → Change*.

| Macro | Default | What it controls |
| --- | --- | --- |
| `{$DB.SESSION}` | `infobus` | Agent 2 session (simovilab-plugins.conf) and PostgreSQL database name used by the simovilab-database template linked to the same host. |
| `{$INFOBUS.SETUP.FACTOR}` | `2` | Times the daily median connection-setup cost that fires the alert. |
| `{$INFOBUS.SETUP.MIN_MS}` | `5` | Minimum (ms) to alert on connection-setup cost. |
| `{$INFOBUS.T204.FACTOR}` | `2` | Times the daily median 204 latency that fires the alert. |
| `{$LATENCY_BASE_B_MS}` | `130` | b in T_base(t): fixed request cost (ms). Written by calibration. |
| `{$BETA}` | `0.35` | β: weight of active buses (ρ). β = c·V_max ÷ mean T_base with buses. |
| `{$LATENCY_BASE_DELTA_MS}` | `0` | δ in T_base(t): margin, percentile `MACDT_CALIB_DELTA_PCT` (99) of the regression residuals. |
| `{$GPS_FACTOR}` | `0.7` | Factor that tightens T_warn when GPS coverage is critical. |
| `{$LATENCY_BASE_M_MS}` | `0` | m in T_base(t): ms per scheduled arrival in 5 h. With 0, T_base is constant. |
| `{$LATENCY_BASE_MS}` | `175` | T_base seed. Used only when N(t) is missing or stale: days without service or a probe failure. On a day without service it is the idle threshold. It can be changed in operation as a host macro on srv-infobus; the loop reads it every cycle. |
| `{$LATENCY_MIN_MS}` | `91` | T_warn floor (ms). |
| `{$LATENCY_SLO_MS}` | `400` | T_warn ceiling (ms). |
| `{$Q_CRIT}` | `150` | Not used yet (infobus Redis event queue). |
| `{$Q_WARN}` | `80` | Not used yet (infobus Redis event queue). |
| `{$LATENCY_CRIT_MS}` | `200` | L_api critical threshold: the non-functional requirement. MACDT never changes it. |
| `{$LATENCY_WARN_MS}` | `175` | L_api warning threshold. Overwritten every minute by the MACDT loop (host macro). |
| `{$LATENCY_WARN_WINDOW}` | `30m` | Time the p95 must stay above T_warn for the "sostenido" high alert. |

## Dashboard

- **Operación infobus → Operación** (10 widgets): *LATENCY_WARN_MS actual (escrito por MACDT)*, *Hora local*, *Estado del bucle MACDT*, *L_api p95 (última hora)*, *Too Many Requests (429)*, *API INFOBUS*, *T_warn = clamp(T_base(t) + F_crit·(δ + β·ρ·T_base(t)),  {T_FLOOR, T_RNF})*, *N(t). llegadas programas en 5 horas*, *Latencia de la API vs umbral de MACDT*, *Desglose de latencia*

## Items

<details>
<summary>31 items</summary>

| Name | Key | Type | Units |
| --- | --- | --- | --- |
| Sonda de la API de InfoBus | `infobus.api` | Agent (active) | — |
| Buses en camino a la parada medida | `infobus.api.buses_parada` | Dependent | — |
| Primera peticion de la sesion (abre la conexion) | `infobus.api.health_cold_ms` | Dependent | ms |
| Piso de transporte, conexion abierta | `infobus.api.health_ms` | Dependent | ms |
| Disponibilidad de /health/ | `infobus.api.health_ok` | Dependent | — |
| L_api maxima del ciclo | `infobus.api.lat_max` | Dependent | ms |
| L_api p50 del ciclo | `infobus.api.lat_p50` | Dependent | ms |
| L_api p90 del ciclo | `infobus.api.lat_p90` | Dependent | ms |
| L_api p95 real, ventana de 1 h | `api_latency_p95_ms` | Calculated | ms |
| Latencia en día sin servicio (respuestas 204) | `infobus.api.lat_sin_servicio` | Dependent | ms |
| Latencia en día sin servicio p95, ventana de 1 h (204) | `infobus.api.lat_sin_servicio_p95_1h` | Calculated | ms |
| Llegadas programadas en 5 h, N(t) | `infobus.api.llegadas` | Dependent | — |
| N(t) para MACDT: p95 de llegadas, ventana de 1 h | `infobus.api.llegadas_p95_1h` | Calculated | — |
| API de InfoBus responde correctamente | `infobus.api.ok` | Dependent | — |
| Costo de la consulta, aislado del transporte | `infobus.api.query_p50` | Dependent | ms |
| Costo de abrir la conexión (DNS + TCP) | `infobus.api.setup_ms` | Dependent | ms |
| Día sin servicio (next-trips responde 204) | `infobus.api.sin_servicio` | Dependent | — |
| Eleccion automatica de parada activa | `infobus.api.stop_auto` | Dependent | — |
| Parada medida por la sonda | `infobus.api.stop_id` | Dependent | — |
| Horas de paso en 5 h de la parada medida (pico) | `infobus.api.stop_pico_5h` | Dependent | — |
| Tabla API INFOBUS (HTML) | `infobus.api.tabla_html` | Dependent | — |
| Conexion TCP al orchestrator | `infobus.api.tcp_connect_ms` | Dependent | ms |
| Too Many Requests (429): peticiones rechazadas por la cuota | `infobus.api.throttled` | Dependent | — |
| Externo - interno: red + TLS + Traefik | `infobus.net.delta_ms` | Calculated | ms |
| Red: RTT de srv-gestion a srv-infobus, promedio 15 min | `infobus.net.rtt_ms` | Calculated | ms |
| TLS + Traefik (sin red) | `infobus.net.tls_traefik_ms` | Calculated | ms |
| Resultado de la calibración de MACDT | `macdt.calib` | Trapper | — |
| Detalle de la calibración de MACDT | `macdt.calib.info` | Trapper | — |
| Estado del bucle MACDT | `macdt.status` | Trapper | — |
| T_base(t) calculado por MACDT | `macdt.t_base` | Trapper | ms |
| T_warn escrito por MACDT | `macdt.t_warn` | Trapper | ms |
| Ecuación de T_warn con valores | `macdt.t_warn.eq` | Trapper | — |

</details>

## Notes

- **Rate limit:** next-trips allows 30 requests per minute per IP. The probe uses 10; if **La sonda agota su cuota** fires, the cycle measured the 429, not the latency, and the latency alerts are suppressed.
- **Real p95:** with 10 requests the p95 of the burst is the maximum. The real p95 is `api_latency_p95_ms`, computed by the server over about 60 cycles of the last hour.
- **`{$LATENCY_WARN_MS}` is a host macro written every minute by the MACDT loop.** The template value is only the seed.

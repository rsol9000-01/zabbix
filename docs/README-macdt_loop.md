# `macdt_loop.py` · MACDT adaptive threshold loop

![Static Badge](https://img.shields.io/badge/language-Python_3.12-white?logo=python)
![Static Badge](https://img.shields.io/badge/runs_in-macdt--loop-white?logo=docker)
![Static Badge](https://img.shields.io/badge/API-Zabbix_JSON--RPC-white?logo=zabbix)

Executor of the MACDT loop (F5). Every minute it reads the transit load from databus and N(t) from infobus through the Zabbix API, computes the infobus latency warning threshold, and writes it as the `{$LATENCY_WARN_MS}` host macro on Infobus-host. It also calibrates the T_base(t) line from the probe's own data. It follows the MAPE-K model:

| Phase | What the loop does |
| --- | --- |
| **Monitor** | Reads ρ, V_gps and the service window gate from databus, and N(t) from infobus |
| **Analyze** | Decides whether to tighten the threshold because of degraded GPS coverage |
| **Plan** | Computes `T_warn = clamp(T_base(t) + F × (δ + β·ρ·T_base(t)), T_floor, T_RNF)`, with `T_base(t) = b + m·N(t)`, the normal p95 for that load of arrivals. F only shrinks the margin `δ + β·ρ·T_base(t)` |
| **Execute** | Writes `{$LATENCY_WARN_MS}` as a host macro on Infobus-host |
| **Knowledge** | Records each cycle in `history.jsonl` |

## Overview

| Item | Value |
| --- | --- |
| **Location** | `scripts/user_scripts/macdt_loop.py`, mounted as `/macdt_loop.py` |
| **Runs on** | The `macdt-loop` container on the server (srv-gestion), image `simovilab/macdt-loop:1.0` ([`agent2/Dockerfile_local`](../agent2/Dockerfile_local)) |
| **Run by** | The container entrypoint, as a continuous loop, after `zabbix-init` ends successfully |
| **Talks to** | Zabbix JSON-RPC API (`ZBX_API_URL`) |
| **Writes** | Host macros on Infobus-host, trapper items, files in `/var/lib/macdt` (volume `macdt_state`) |
| **Dependencies** | `requests` |

```mermaid
flowchart LR
  subgraph ZBX["Zabbix (API)"]
    DB["Databus-host<br/>load_ratio_1h (ρ) · gps_coverage_pct<br/>in_service_window · active_trips · max_concurrent_trips"]
    IB["Infobus-host<br/>infobus.api.llegadas_p95_1h (N)"]
    MAC["Template and host macros<br/>T_BASE · B · M · DELTA · BETA · F_CRIT…"]
    OUT["{$LATENCY_WARN_MS}<br/>host macro"]
    TR["Trappers<br/>macdt.status · t_warn · t_base · t_warn.eq"]
  end
  DB --> L["macdt_loop.py<br/>every MACDT_INTERVAL s"]
  IB --> L
  MAC --> L
  L --> OUT
  L --> TR
  L --> H[("history.jsonl<br/>state.json")]
```

## Usage

### Quick start

The loop starts with the server stack. To check it:

```bash
docker logs --tail 5 macdt-loop    # one line per minute with N, T_base, ρ and T_warn
```

One-off runs inside the container:

```bash
docker exec macdt-loop python3 /macdt_loop.py --once --dry-run        # one test cycle, no writes
docker exec macdt-loop python3 /calibration_data_test.py               # check whether the data can calibrate β, no writes
docker exec macdt-loop python3 /macdt_loop.py --calibrate --dry-run   # compute the line and show it, no writes
docker exec macdt-loop python3 /macdt_loop.py --calibrate             # calibrate and apply if it passes the guards
docker exec macdt-loop python3 /macdt_loop.py --calibrate --force     # apply even if it changes more than MACDT_CALIB_MAX_DRIFT
```

### How to

#### 1. Prerequisites

- `zabbix-init` finished successfully: the `macdt-loop` service waits for it.
- Databus-host and Infobus-host registered, with the `simovilab-databus` and `simovilab-infobus` templates.
- `API_WEB_USER` and `API_WEB_PASS` in `.env`: the loop logs in with them.

#### 2. Review the variables

`docker-compose.yml` passes them from `.env`. Every variable has a default except the credentials.

| Variable | Default | Use |
| --- | --- | --- |
| `ZBX_API_URL` | `http://zabbix-dashboard:8080/api_jsonrpc.php` | API address (from `API_URL`) |
| `ZBX_API_USER`, `ZBX_API_PASS` | *(required)* | API user (from `API_WEB_USER` and `API_WEB_PASS`) |
| `MACDT_HOST_DATABUS`, `MACDT_HOST_INFOBUS` | `Databus-host`, `Infobus-host` | Host names in Zabbix |
| `MACDT_TPL_DATABUS`, `MACDT_TPL_INFOBUS` | `simovilab-databus`, `simovilab-infobus` | Templates with the calculation macros |
| `MACDT_INTERVAL` | `60` | Seconds between cycles |
| `MACDT_MAX_AGE` | `180` | Maximum accepted data age (s) |
| `MACDT_STATE_DIR` | `/var/lib/macdt` | Folder of the state and history files |
| `MACDT_CALIB_MODE` | `manual` | `manual` (only with `--calibrate`) or `daily` |
| `MACDT_CALIB_HOUR` | `03:30` | Time of the daily calibration (`HH:MM`, container `TZ`) |
| `MACDT_CALIB_WINDOW_D` | `7` | Days of data used by the calibration |
| `MACDT_CALIB_MIN_R2` | `0.8` | Minimum R² to apply a calibration |
| `MACDT_CALIB_MIN_POINTS` | `300` | Minimum points to apply a calibration |
| `MACDT_CALIB_MAX_DRIFT` | `0.25` | Maximum change from the current line before holding it |
| `MACDT_CALIB_DELTA_PCT` | `99` | Percentile of the residuals used as δ (50 to 100) |
| `ZBX_SERVER`, `ZBX_SERVER_PORT` | `zabbix-server-pgsql`, `10051` | Read for compatibility. Trappers are sent through the API, not through this port |

After changing `.env`, recreate the container:

```bash
docker compose up -d --no-deps --force-recreate macdt-loop
```

After changing only the script, a restart is enough:

```bash
docker compose restart macdt-loop
```

#### 3. What one cycle does

1. Reads the last value and time of `load_ratio_1h`, `gps_coverage_pct`, `in_service_window`, `active_trips`, `max_concurrent_trips` and `gtfs.fetch_ok` from Databus-host.
2. Reads the calculation macros from both templates. Host macros on Infobus-host override them.
3. If ρ is missing or older than `MACDT_MAX_AGE`, marks the cycle as **degraded**: keeps the current threshold, sends `macdt.status = 0` and ends.
4. If the service window is closed or V_gps is older than `MACDT_MAX_AGE`, ignores V_gps and resets the hysteresis.
5. Computes the GPS factor F (see [GPS factor](#gps-factor)).
6. Reads N(t) (`infobus.api.llegadas_p95_1h`). If it is missing or stale, uses `{$LATENCY_BASE_MS}` as T_base and δ = 0; otherwise `T_base = b + m·N` and δ = `{$LATENCY_BASE_DELTA_MS}`.
7. Computes T_warn and clamps it between `{$LATENCY_MIN_MS}` and `{$LATENCY_SLO_MS}`.
8. Writes `{$LATENCY_WARN_MS}` on Infobus-host (create, update or no change), saves the hysteresis state and sends the trappers.
9. Appends the cycle to `history.jsonl` and prints one log line.

With `MACDT_CALIB_MODE=daily`, before the first cycle at or after `MACDT_CALIB_HOUR` each day, the loop runs a calibration.

#### 4. Calibrate T_base(t) and β

Before calibrating, check the data with `scripts/user_scripts/calibration_data_test.py`. It is mounted in the container at `/calibration_data_test.py`, so it does not need to be copied:

```bash
docker exec macdt-loop python3 /calibration_data_test.py           # window of MACDT_CALIB_WINDOW_D days
docker exec macdt-loop python3 /calibration_data_test.py --dias 3  # another window
```

It reads the same data as the calibration and writes nothing. It shows the points per number of active buses and the correlation between arrivals (N) and buses (V), and ends with `SUFICIENTE` when β can be measured.

The calibration fits `latency = b + m·N + c·V` over the last `MACDT_CALIB_WINDOW_D` days:

- `latency` = `api_latency_p95_ms`, `N` = `infobus.api.llegadas_p95_1h` (the same p95 that the alert compares and that the loop uses as N(t)), joined by minute.
- `V` = p95 of the last hour of `active_trips` of databus at each point, the same statistic as the latency and as `load_ratio_1h`. The latest value must be no older than `MACDT_MAX_AGE`.
- δ = percentile `MACDT_CALIB_DELTA_PCT` (99 by default) of the residuals (never below 0).
- β = c × V_max ÷ mean T_base while buses are running. With no buses in the window, c cannot be measured and β is kept.

It applies the result only if it passes every guard:

| Guard | Condition | If it fails |
| --- | --- | --- |
| Enough data | At least `MACDT_CALIB_MIN_POINTS` points | Rejected (`macdt.calib = 0`) |
| Fit | R² ≥ `MACDT_CALIB_MIN_R2` and m > 0 | Rejected (`macdt.calib = 0`) |
| Drift | The new line (at low and high N of the window) and β change no more than `MACDT_CALIB_MAX_DRIFT` from the current ones. Checked only when a previous calibration (m > 0) exists | Held (`macdt.calib = 2`), unless `--force` |

When applied (`macdt.calib = 1`), it writes `{$LATENCY_BASE_M_MS}`, `{$LATENCY_BASE_B_MS}`, `{$LATENCY_BASE_DELTA_MS}` and, if measured, `{$BETA}` as host macros on Infobus-host. A held calibration fires the alert *MACDT: la latencia de infobus cambió más de lo permitido*; a person reviews it and applies it with `--calibrate --force` if it is the new normal.

Until the first calibration, `m = 0` and `δ = 0`, so T_base equals `{$LATENCY_BASE_B_MS}` (130 ms).

On a day without service next-trips answers 204, so there is no N(t) and T_base takes the seed `{$LATENCY_BASE_MS}` (175 ms): it is the idle threshold. The alert *Latencia de día sin servicio sobre el umbral de MACDT (204)* compares the last-hour p95 of the 204 responses against it.

#### 5. Verify

```bash
docker logs --tail 5 macdt-loop
docker exec macdt-loop tail -n 3 /var/lib/macdt/history.jsonl
```

In the frontend: **Data collection → Hosts → Infobus-host → Macros** shows `{$LATENCY_WARN_MS}` as a host macro. **Monitoring → Latest data** shows `macdt.status = 1` and the current `macdt.t_warn`.

#### Common operations

```bash
docker logs -f macdt-loop                                            # follow the loop
docker exec macdt-loop python3 /macdt_loop.py --once --dry-run        # test without writing
docker exec macdt-loop python3 /calibration_data_test.py             # check the data before calibrating
docker exec macdt-loop python3 /macdt_loop.py --calibrate --dry-run   # preview a calibration
docker compose restart macdt-loop                                    # after changing the script
```

## Reference

### Options

| Option | Description |
| --- | --- |
| *(none)* | Continuous loop, one cycle every `MACDT_INTERVAL` seconds |
| `--once` | Run one cycle and exit |
| `--dry-run` | Compute and show, without writing macros, history or trappers |
| `--calibrate` | Calibrate b, m, δ and β and exit |
| `--force` | With `--calibrate`: apply even if the line changes more than `MACDT_CALIB_MAX_DRIFT` |

### Values sent to Zabbix

All are trapper items on Infobus-host, sent with `history.push` through the API.

| Item | When | Value |
| --- | --- | --- |
| `macdt.status` | Every cycle | `1` OK; `0` degraded or error |
| `macdt.t_warn` | Every OK cycle | T_warn written (ms) |
| `macdt.t_base` | Every OK cycle | T_base(t) used (ms) |
| `macdt.t_warn.eq` | Every OK cycle | Equation with the cycle values, for the dashboard |
| `macdt.calib` | After a calibration | `1` applied; `0` rejected; `2` held |
| `macdt.calib.info` | After a calibration | JSON with b, m, c, δ, β, R², points and drift |

### Macros

| Macro | Read or written | Role |
| --- | --- | --- |
| `{$LATENCY_WARN_MS}` | Written (host) | Output: warning threshold |
| `{$LATENCY_BASE_MS}` | Read | T_base seed when N(t) is missing; on days without service it is the idle threshold |
| `{$LATENCY_BASE_B_MS}`, `{$LATENCY_BASE_M_MS}`, `{$LATENCY_BASE_DELTA_MS}` | Read; written by calibration (host) | T_base(t) line |
| `{$BETA}` | Read; written by calibration (host) | Weight of ρ |
| `{$GPS_FACTOR}` | Read | Factor applied when GPS coverage is critical |
| `{$GPS_COVERAGE_CRIT_PCT}`, `{$GPS_COVERAGE_WARN_PCT}` | Read | Hysteresis limits of the GPS factor |
| `{$LATENCY_MIN_MS}`, `{$LATENCY_SLO_MS}` | Read | T_warn floor and ceiling |

`{$LATENCY_CRIT_MS}` (200 ms, the non-functional requirement) is never changed.

### GPS factor

| State | Changes when | F |
| --- | --- | --- |
| Normal | 3 consecutive samples below `{$GPS_COVERAGE_CRIT_PCT}` → Tightened | `1.0` |
| Tightened | One sample above `{$GPS_COVERAGE_WARN_PCT}` → Normal | `{$GPS_FACTOR}` |
| No GPS data, window closed or stale V_gps | Resets to Normal | `1.0` |

### State files

| File | Content |
| --- | --- |
| `state.json` | Hysteresis state of the GPS factor |
| `history.jsonl` | One JSON line per cycle and per calibration |
| `calib.json` | Day of the last daily calibration |

They live in the `macdt_state` volume and survive restarts.

### Design decisions

| Decision | Reason |
| --- | --- |
| Host macro, not template macro | `zabbix-init` reimports templates with `updateExisting`. A template macro would go back to its seed on every redeployment |
| Reads `load_ratio_1h` instead of computing ρ | That item already applies `{$LOAD_RATIO_CAP}`. Computing it again would duplicate the definition |
| ρ is the 1 h p95 of active trips | The alert compares the 1 h p95 of the latency, and N(t) is a 1 h p95 too. With the current count, the threshold fell as soon as a bus ended its trip, while the latency p95 still carried that hour of data |
| GPS factor only with the window open | With no buses, Zabbix keeps the last V_gps of the day. Using it would tighten the threshold at night |
| Freshness check | Writing a threshold from stale data is worse than not writing one |
| Persistence and hysteresis | Without them, one bad sample would tighten the threshold and the next would release it |
| Drift guard | Keeps the loop from learning a degradation as the new normal |
| Trappers through the API | Auto-registered hosts accept PSK only; an unencrypted connection to `10051` would be rejected silently |

## Security notes

- **API user:** the loop uses the administrator in `API_WEB_USER`. Its password lives only in `.env`.
- **Writes:** the loop changes only host macros on Infobus-host and its trapper items. It never changes templates or `{$LATENCY_CRIT_MS}`.

## Documentation

- [`README.md`](../README.md#macdt-loop-and-calibration): MACDT loop and calibration.
- [`docker-compose.yml`](../docker-compose.yml): `macdt-loop` service.
- [`templates/simovilab-infobus.yml`](../templates/simovilab-infobus.yml): MACDT macros and trapper items.
- [`infobus_probe.py`](../scripts/user_scripts/infobus_probe.py): source of N(t) and the latency. See [its README](README-infobus_probe.md).
- [`gtfsrt_probe.py`](../scripts/user_scripts/gtfsrt_probe.py) and [`gtfs_service_profile.py`](../scripts/user_scripts/gtfs_service_profile.py): sources of V_gps, V_trips and the window.
# `simovilab-databus` · MACDT layer D (transit domain)

![Static Badge](https://img.shields.io/badge/Zabbix-7.4-white?logo=zabbix) ![Static Badge](https://img.shields.io/badge/file-templates%2Fsimovilab-databus.yml-white)

Domain layer of databus. It measures whether the realtime transit data that databus publishes is complete and fresh: GTFS-RT feeds (`vehicle_positions.pb`, `trip_updates.pb`), the static GTFS, the service window derived from the schedule and the fleet load ρ that feeds the MACDT loop. Alerts only fire during service hours, so nights and days without service do not raise false alarms. All the alerts gated by service hours ("sin viajes", "déficit", GPS coverage, predictions completeness and timestamp filler) use the service gate and S(t) that the probe evaluates at its own minute (`gtfs.gate`, `gtfs.s_t`), the same instant as the values they compare.

## Overview

| | |
| --- | --- |
| **File** | [`templates/simovilab-databus.yml`](../templates/simovilab-databus.yml) |
| **Template** | `simovilab-databus` |
| **Linked to** | `srv-databus`, through `ROLE_DATABUS_TEMPLATE_*` (autoregistration metadata `docker-autoreg databus`). It also defines `{$DB.SESSION} = databus`, used by `simovilab-database` on the same host. |
| **Contents** | 51 items, 22 alerts, 18 macros |

## Requirements

| Requirement | Why | Where |
| --- | --- | --- |
| `gtfsrt_probe.py` (`gtfs.probe[{$MACDT.STALE_S}]`) | Master of all `gtfs.*` items. With `--horario` it also reports `gtfs.gate` and `gtfs.s_t` for its own minute | [README](README-gtfsrt_probe.md) |
| `gtfs_service_profile.py` (`macdt.window`, `databus.static`) | Service window and scheduled trips from the SIMOVI GTFS; static GTFS published by databus. `macdt.window` also saves the day's schedule for the probe (`--cache-horario /tmp/simovilab-horario.json`) | [README](README-gtfs_service_profile.md) |
| Custom query `databus_static.sql` and `GRANT SELECT ON feed_feed TO zabbix_ro` | `databus.static.lm`, `databus.static.age_s` and `databus.static.version_texto`: the `feed.zip` of databus has no `Last-Modified` header, so the version of its version is read from `feed_feed.http_last_modified` | `agent2/pgsql-queries/`, [database guide](README-template-simovilab-database.md) |
| Agent on the databus Docker network | The probes call `http://orchestrator:8000` | `AGENT_DOCKER_NETWORK` in the agent `.env` |
| NTP on the databus server | The probe compares vehicle timestamps against the current time | Host |
| `simovilab servidor y sistema operativo` on the same host | **Capa D: sonda sin datos** depends on **Server DOWN!!!** | Role templates in `.env` |

## Alert tree

An arrow goes from the alert that suppresses to the alert that is suppressed: while the upper one is open, the lower one does not open. The lower severity of a pair depends on the higher one, so only the most serious level of a problem is shown.

```mermaid
flowchart TD
  T0["Server DOWN!!!<br/><i>Disaster · other template</i>"]
  T1["Sin viajes activos sostenido<br/><i>Disaster</i>"]
  T2["Capa D: feed GTFS-RT no alcanzable<br/><i>High</i>"]
  T3["Capa D: sonda sin datos<br/><i>High</i>"]
  T4["Cobertura GPS crítica<br/><i>High</i>"]
  T5["Feed GTFS-RT muy atrasado<br/><i>High</i>"]
  T6["Déficit de viajes<br/><i>Average</i>"]
  T7["SIMOVI no sirve el GTFS estático<br/><i>Average</i>"]
  T8["databus no publica el GTFS estático<br/><i>Average</i>"]
  T9["Cobertura GPS baja<br/><i>Warning</i>"]
  T10["Completitud de predicciones baja<br/><i>Warning</i>"]
  T11["Feed GTFS-RT atrasado<br/><i>Warning</i>"]
  T12["Más viajes que el máximo programado<br/><i>Information</i>"]
  T13["Sin viajes activos<br/><i>Warning</i>"]
  T14["Sospecha de relleno de timestamps<br/><i>Warning</i>"]
  T15["El GTFS que publica databus está desactualizado<br/><i>Warning</i>"]
  T16["Completitud de predicciones crítica<br/><i>High</i>"]
  T17["Sin viajes activos (aviso)<br/><i>Information</i>"]
  T18["Capa D: la sonda no tiene el horario<br/><i>Warning</i>"]
  T2 --> T9
  T2 --> T4
  T2 --> T10
  T2 --> T6
  T2 --> T11
  T2 --> T5
  T2 --> T12
  T2 --> T13
  T2 --> T1
  T2 --> T14
  T3 --> T9
  T3 --> T4
  T3 --> T10
  T3 --> T6
  T3 --> T11
  T3 --> T5
  T3 --> T12
  T3 --> T13
  T3 --> T1
  T3 --> T14
  T4 --> T9
  T5 --> T11
  T7 --> T15
  T0 --> T3
  T1 --> T13
  T8 --> T15
  T2 --> T16
  T3 --> T16
  T16 --> T10
  T2 --> T17
  T3 --> T17
  T13 --> T17
  T13 --> T6
  T2 --> T18
  T3 --> T18
```

## Alerts

| Alert | Severity | Fires when | Suppressed by |
| --- | --- | --- | --- |
| GTFS estático vencido | Disaster | The GTFS calendar has no valid days left. | — |
| Sin viajes activos sostenido | Disaster | During service hours, with scheduled trips, {$SIN_VIAJES.DISASTER} (10 min) without any trip in the feed. Closes when a trip starts, at a schedule gap or outside service hours. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Feed GTFS-RT muy atrasado | High | The trip-updates feed is older than {$FEED_AGE_CRIT_S} s in 2 consecutive probe readings (one per minute). | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Capa D: feed GTFS-RT no alcanzable | High | The probe could not download the realtime feed. | — |
| Disponibilidad del feed bajo el SLO (R6) | High | Over the last 30 days the GTFS-RT feed downloaded fine in less than {$AVAILABILITY_SLO_PCT} % of the service-hour minutes (`availability_pct`). | — |
| Capa D: sonda sin datos | High | 5 min without data from gtfs.probe. | Server DOWN!!! |
| GTFS estático por vencer | High | {$MACDT.CAL.DIAS.WARN} days or less of calendar left. | — |
| Capa D: ventana operativa no derivable | High | The service window could not be derived from the GTFS. | — |
| Cobertura GPS crítica | High | During service hours, less than {$GPS_COVERAGE_CRIT_PCT} % of vehicles with fresh GPS for 5 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Completitud de predicciones crítica | High | During service hours, completeness below {$TRIP_COMPLETENESS_CRIT_PCT} % for 5 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| databus no publica el GTFS estático | Average | The databus feed.zip does not return 200. | — |
| SIMOVI no sirve el GTFS estático | Average | Downloading the source gtfs.zip does not return 200. | — |
| Déficit de viajes | Average | During service hours, half or more of the scheduled trips are missing from the feed for 5 min. Closes at a schedule gap. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Sin viajes activos |
| Feed GTFS-RT atrasado | Warning | The trip-updates feed is older than {$FEED_AGE_WARN_S} s in 2 consecutive probe readings (one per minute). | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Feed GTFS-RT muy atrasado |
| Cobertura GPS baja | Warning | During service hours, less than {$GPS_COVERAGE_WARN_PCT} % of vehicles with fresh GPS for 5 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Cobertura GPS crítica |
| Completitud de predicciones baja | Warning | During service hours, completeness below {$TRIP_COMPLETENESS_WARN_PCT} % for 5 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Completitud de predicciones crítica |
| Más viajes que el máximo programado | Information | More trips in the feed than the schedule maximum for 5 min. Context, not a failure: late or early runs overlap. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Sin viajes activos (aviso) | Information | During service hours, with scheduled trips, {$SIN_VIAJES.AVISO} (3 min) without trips in the feed. Usually a bus that finished its trip before the scheduled time. Closes when a trip starts, at a schedule gap or outside service hours. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Sin viajes activos |
| Sin viajes activos | Warning | During service hours, with scheduled trips, {$SIN_VIAJES.WARN} (5 min) without trips in the feed. Closes when a trip starts, at a schedule gap or outside service hours. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Sin viajes activos sostenido |
| Capa D: la sonda no tiene el horario | Warning | For 5 min, gtfs.probe cannot use the schedule saved by macdt.window (missing or older than 600 s). Meanwhile `gtfs.gate` and `gtfs.s_t` are 0 and the alerts gated by service hours cannot fire. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Sospecha de relleno de timestamps | Warning | During service hours, more than {$MACDT.TSFILL.WARN} % of vehicles carry the header time for 10 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| El GTFS que publica databus está desactualizado | Warning | SIMOVI publishes a newer static GTFS version than the one databus holds (gap above {$STATIC_FEED_LAG_WARN_S} s) during {$STATIC_FEED_LAG_WINDOW}. | databus no publica el GTFS estático, SIMOVI no sirve el GTFS estático |

## Macros

Override a macro on the host to keep the change after the next import: *Data collection → Hosts → host → Macros → Inherited and host macros → Change*.

| Macro | Default | What it controls |
| --- | --- | --- |
| `{$AVAILABILITY_SLO_PCT}` | `99` | R6: minimum GTFS-RT feed availability during service hours over 30 days. 99 % of 339.1 h a month leaves an error budget of 203.5 min. |
| `{$CELERY.CONSUMERS.MIN:"celery"}` | `0` | Default Celery queue `celery`: no databus worker reads it. Keeps the `simovilab-celery` alert *no worker listening* closed for this queue only. |
| `{$DB.SESSION}` | `databus` | Agent 2 session (simovilab-plugins.conf) and PostgreSQL database name used by the simovilab-database template linked to the same host. |
| `{$MACDT.CAL.DIAS.WARN}` | `7` | Days in advance to warn that the GTFS calendar expires. |
| `{$TRIP_COMPLETENESS_CRIT_PCT}` | `80` | Minimum trip-updates completeness (critical level, %). |
| `{$TRIP_COMPLETENESS_WARN_PCT}` | `90` | Minimum trip-updates completeness before warning (%). |
| `{$LOAD_RATIO_CAP}` | `1.2` | Cap for ρ (fleet load). |
| `{$MACDT.STALE_S}` | `60` | Seconds a position counts as fresh. Must equal databus TELEMETRY_GRACE_S. |
| `{$MACDT.TSFILL.WARN}` | `50` | % of vehicles carrying the header time that counts as filler. |
| `{$FEED_AGE_CRIT_S}` | `70` | Maximum trip-updates feed age before the high alert (below the 75 s infobus tolerates). |
| `{$FEED_AGE_WARN_S}` | `45` | Maximum trip-updates feed age before warning (3 cycles of 15 s). |
| `{$GPS_COVERAGE_CRIT_PCT}` | `70` | % of fresh GPS below which F_crit (3 cycles) and the high alert activate. |
| `{$GPS_COVERAGE_WARN_PCT}` | `85` | % of fresh GPS below which a warning fires. F_crit is released above it. |
| `{$STATIC_FEED_LAG_WINDOW}` | `25h` | Tiempo máximo que databus puede servir una versión del GTFS estático más vieja que la de SIMOVI: 1 h para detectar el cambio (revisión horaria a los :30) + 24 h hasta la siguiente exportación diaria |
| `{$STATIC_FEED_LAG_WARN_S}` | `0` | Allowed gap (s) between the version date of SIMOVI and the one of databus. Both dates are the same `Last-Modified` of SIMOVI, so the same version gives exactly 0. |
| `{$SIN_VIAJES.AVISO}` | `3m` | Time with scheduled trips and none running before "Sin viajes activos (aviso)" (Information). Must be shorter than `{$SIN_VIAJES.WARN}`. |
| `{$SIN_VIAJES.WARN}` | `5m` | Same, for "Sin viajes activos" (Warning). Must be between `{$SIN_VIAJES.AVISO}` and `{$SIN_VIAJES.DISASTER}`. |
| `{$SIN_VIAJES.DISASTER}` | `10m` | Same, for "Sin viajes activos sostenido" (Disaster). |

## Dashboard

- **Operación databus → Operación** (29 widgets): *Horario de servicio*, *Huecos sin buses programados*, *Vehículos del feed: edad de la posición GPS (ahora − timestamp)*, *Horario de operación*, *Viajes en el feed (V_trips)*, *Viajes máximos programados*, *Viajes programados ahora*, *Carga de transporte (ρ)*, *Viajes sin paradas por delante*, *Vehículos en el feed*, *Con GPS fresco*, *Con GPS viejo*, *Sin timestamp*, *Cobertura GPS % (V_gps)*, *Umbral de GPS fresco*, *Edad máxima del GPS*, *Edad p95 del GPS*, *Edad del feed (V_age)*, *Desfase del GTFS estático (SIMOVI − databus)*, *Completitud predicciones %*, *Completitud posiciones %*, *Días de vigencia del GTFS*, *Viajes en el feed vs programados y máximo*, *Vehículos del feed por estado del GPS*, *Carga de transporte (ρ)*, *Edad de la posición GPS*, *Edad del feed GTFS-RT*, *GTFS estático publicado por SIMOVI (versión · días)*, *GTFS estático vigente en databus (versión · días)*

## Items

<details>
<summary>51 items</summary>

| Name | Key | Type | Units |
| --- | --- | --- | --- |
| GTFS estático publicado por databus | `databus.static` | Agent (active) | — |
| databus: versión vigente del estático (raw) | `pgsql.custom.query["{$DB.SESSION}",,,,databus_static]` | Agent (active) | — |
| databus: antigüedad del estático | `databus.static.age_s` | Dependent | s |
| databus: desfase del estático frente a la fuente | `static_feed_lag_s` | Calculated | s |
| databus: fecha de la versión vigente del estático | `databus.static.lm` | Dependent | unixtime |
| databus: versión vigente del estático (texto) | `databus.static.version_texto` | Dependent | — |
| databus: código HTTP del estático | `databus.static.http` | Dependent | — |
| databus: lectura del estático correcta | `databus.static.ok` | Dependent | — |
| V_completeness de predicciones | `trip_completeness_pct` | Dependent | — |
| V_completeness de posiciones | `gtfs.completeness_vp_pct` | Dependent | — |
| Edad máxima de la posición GPS | `gtfs.data_age_max_s` | Dependent | s |
| Calibrar el --stale contra la cadencia real | `gtfs.data_age_p95_s` | Dependent | — |
| V_age del publicador de predicciones | `feed_age_s` | Dependent | s |
| V_age del publicador de posiciones | `gtfs.feed_age_vp_s` | Dependent | s |
| Raíz del árbol de alertas | `gtfs.fetch_ok` | Dependent | — |
| Latencia del endpoint de predicciones | `gtfs.fetch_tu_ms` | Dependent | ms |
| Latencia del endpoint de posiciones | `gtfs.fetch_vp_ms` | Dependent | ms |
| gtfs-Maestro | `gtfs.probe[{$MACDT.STALE_S}]` | Agent (active) | — |
| Umbral de GPS fresco usado por la sonda | `gtfs.stale_s` | Dependent | s |
| Sospecha de relleno de timestamps | `gtfs.ts_igual_header_pct` | Dependent | — |
| Tabla de vehículos del feed (HTML) | `gtfs.vehiculos_html` | Dependent | — |
| Edad de la posición GPS por vehículo | `gtfs.vehiculos_texto` | Dependent | — |
| Vehículos con GPS fresco | `gtfs.v_gps_frescos` | Dependent | — |
| V_gps. Entrada de F_crit | `gps_coverage_pct` | Dependent | — |
| Vehículos sin timestamp | `gtfs.v_gps_sin_ts` | Dependent | — |
| Vehículos con GPS viejo | `gtfs.v_gps_viejos` | Dependent | — |
| V_trips. Entrada de F_load y G_load | `active_trips` | Dependent | — |
| Compuerta de servicio (sonda) | `gtfs.gate` | Dependent | — |
| Viajes programados en el minuto (sonda) | `gtfs.s_t` | Dependent | — |
| La sonda tiene el horario | `gtfs.horario_ok` | Dependent | — |
| Edad del horario que usa la sonda | `gtfs.horario_edad_s` | Dependent | s |
| Viajes sin paradas por delante | `gtfs.v_trips_sin_paradas` | Dependent | — |
| Denominador real de V_gps | `gtfs.v_vehicles` | Dependent | — |
| Calendar age | `macdt.cal_dias_vigencia` | Dependent | — |
| Schedule | `in_service_window` | Dependent | — |
| Horario de servicio (texto) | `macdt.horario_texto` | Dependent | — |
| Huecos sin buses programados (texto) | `macdt.huecos_texto` | Dependent | — |
| scheduled slot | `macdt.hueco_programado` | Dependent | — |
| static_zip_age | `macdt.static_zip_age_s` | Dependent | — |
| SIMOVI: fecha de la versión del GTFS estático | `macdt.static_zip_lm` | Dependent | unixtime |
| SIMOVI: versión del GTFS estático (texto) | `macdt.static_zip_version_texto` | Dependent | — |
| SIMOVI: código HTTP del GTFS estático | `macdt.static_zip_http` | Dependent | — |
| Scheduled trips | `macdt.s_t` | Dependent | — |
| Max trips | `max_concurrent_trips` | Dependent | — |
| macd-Maestro | `macdt.window` | Agent (active) | — |
| Raíz del árbol de la ventana | `macdt.window_ok` | Dependent | — |
| Horario leído del respaldo de databus | `macdt.window_respaldo` | Dependent | — |
| Calculo de p | `load_ratio` | Calculated | — |
| ρ p95 de 1 h (para MACDT) | `load_ratio_1h` | Calculated | — |
| Feed disponible en el minuto de servicio (entrada de R6) | `availability_up` | Dependent | — |
| Disponibilidad del feed en horario de servicio (availability_pct) | `availability_pct` | Calculated | % |

</details>

## Notes

- **ρ (`load_ratio`)** is `V_trips ÷ maximum scheduled trips`, capped at `{$LOAD_RATIO_CAP}`. The MACDT loop reads it every minute to adapt the infobus latency threshold.
- **`{$MACDT.STALE_S}` must match `TELEMETRY_GRACE_S` of databus** (60 s). If it differs, V_gps counts vehicles as fresh or stale with a different rule than databus itself.
- **Timestamp filler:** databus fills `vehicle.timestamp` with the header time on purpose; the probe counts it as fresh only when `vehicle.timestamp >= header.timestamp`. See [README-gtfsrt_probe](README-gtfsrt_probe.md).
- **Service gate measured by the probe:** `macdt.window` and `gtfs.probe` run once a minute at different seconds, so `in_service_window` and `macdt.s_t` can lag up to 1 min behind `active_trips`. At the first seconds of a schedule gap the trip alerts could open with the previous minute's S(t), and at the start and end of the day the other gated alerts could use the gate of the previous minute. That is why `macdt.window` saves the whole day's schedule, minute by minute, to `/tmp/simovilab-horario.json`, and the probe looks up its own minute in it (`gtfs.gate`, `gtfs.s_t`). The file age does not shift the result; above 600 s the probe stops using it and "Capa D: la sonda no tiene el horario" opens.

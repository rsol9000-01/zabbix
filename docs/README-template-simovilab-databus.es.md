# `simovilab-databus` · capa D de MACDT (dominio de transporte)

> [English](README-template-simovilab-databus.md) · **Español**

![Static Badge](https://img.shields.io/badge/Zabbix-7.4-white?logo=zabbix) ![Static Badge](https://img.shields.io/badge/archivo-templates%2Fsimovilab-databus.yml-white)

Capa de dominio de databus. Mide si los datos de transporte en tiempo real que publica databus están completos y frescos: feeds GTFS-RT (`vehicle_positions.pb`, `trip_updates.pb`), el GTFS estático, la ventana de servicio derivada del horario y la carga de flota ρ que alimenta el bucle MACDT. Las alertas solo se disparan en horario de servicio, así que las noches y los días sin servicio no generan falsas alarmas. Todas las alertas que dependen del horario de servicio ("sin viajes", "déficit", cobertura GPS, completitud de predicciones y relleno de timestamps) usan la compuerta de servicio y S(t) que la sonda evalúa en su propio minuto (`gtfs.gate`, `gtfs.s_t`), el mismo instante de los valores que comparan.

## Resumen

| | |
| --- | --- |
| **Archivo** | [`templates/simovilab-databus.yml`](../templates/simovilab-databus.yml) |
| **Plantilla** | `simovilab-databus` |
| **Se vincula a** | `srv-databus`, por `ROLE_DATABUS_TEMPLATE_*` (metadata de autoregistro `docker-autoreg databus`). También define `{$DB.SESSION} = databus`, que usa `simovilab-database` en el mismo host. |
| **Contenido** | 51 ítems, 22 alertas, 18 macros |

## Requisitos

| Requisito | Para qué | Dónde |
| --- | --- | --- |
| `gtfsrt_probe.py` (`gtfs.probe[{$MACDT.STALE_S}]`) | Maestro de todos los ítems `gtfs.*`. Con `--horario` también reporta `gtfs.gate` y `gtfs.s_t` de su propio minuto | [README](README-gtfsrt_probe.md) |
| `gtfs_service_profile.py` (`macdt.window`, `databus.static`) | Ventana de servicio y viajes programados según el GTFS de SIMOVI; GTFS estático que publica databus. `macdt.window` además guarda el horario del día para la sonda (`--cache-horario /tmp/simovilab-horario.json`) | [README](README-gtfs_service_profile.md) |
| Consulta propia `databus_static.sql` y `GRANT SELECT ON feed_feed TO zabbix_ro` | `databus.static.lm`, `databus.static.age_s` y `databus.static.version_texto`: el `feed.zip` de databus no trae el encabezado `Last-Modified`, así que la versión de su versión se lee de `feed_feed.http_last_modified` | `agent2/pgsql-queries/`, [guía de base de datos](README-template-simovilab-database.es.md) |
| Agente en la red Docker de databus | Las sondas llaman a `http://orchestrator:8000` | `AGENT_DOCKER_NETWORK` en el `.env` del agente |
| NTP en el servidor de databus | La sonda compara los timestamps de los vehículos con la hora actual | Host |
| `simovilab servidor y sistema operativo` en el mismo host | **Capa D: sonda sin datos** depende de **Server DOWN!!!** | Plantillas del rol en `.env` |

## Árbol de alertas

Cada flecha va de la alerta que suprime a la alerta suprimida: mientras la de arriba está abierta, la de abajo no se abre. En cada par, la de menor severidad depende de la de mayor, así solo se muestra el nivel más grave de un problema.

```mermaid
flowchart TD
  T0["Server DOWN!!!<br/><i>Desastre · otra plantilla</i>"]
  T1["Sin viajes activos sostenido<br/><i>Desastre</i>"]
  T2["Capa D: feed GTFS-RT no alcanzable<br/><i>Alta</i>"]
  T3["Capa D: sonda sin datos<br/><i>Alta</i>"]
  T4["Cobertura GPS crítica<br/><i>Alta</i>"]
  T5["Feed GTFS-RT muy atrasado<br/><i>Alta</i>"]
  T6["Déficit de viajes<br/><i>Media</i>"]
  T7["SIMOVI no sirve el GTFS estático<br/><i>Media</i>"]
  T8["databus no publica el GTFS estático<br/><i>Media</i>"]
  T9["Cobertura GPS baja<br/><i>Advertencia</i>"]
  T10["Completitud de predicciones baja<br/><i>Advertencia</i>"]
  T11["Feed GTFS-RT atrasado<br/><i>Advertencia</i>"]
  T12["Más viajes que el máximo programado<br/><i>Información</i>"]
  T13["Sin viajes activos<br/><i>Advertencia</i>"]
  T14["Sospecha de relleno de timestamps<br/><i>Advertencia</i>"]
  T15["El GTFS que publica databus está desactualizado<br/><i>Advertencia</i>"]
  T16["Completitud de predicciones crítica<br/><i>Alta</i>"]
  T17["Sin viajes activos (aviso)<br/><i>Información</i>"]
  T18["Capa D: la sonda no tiene el horario<br/><i>Advertencia</i>"]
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

## Alertas

Los nombres de las alertas son los que muestra Zabbix.

| Alerta | Severidad | Se dispara cuando | La suprime |
| --- | --- | --- | --- |
| GTFS estático vencido | Desastre | El calendario del GTFS ya no tiene días vigentes. | — |
| Sin viajes activos sostenido | Desastre | En horario de servicio y con viajes programados, {$SIN_VIAJES.DISASTER} (10 min) sin ningún viaje en el feed. Se cierra cuando empieza un viaje, al entrar a un hueco del horario o fuera de horario. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Feed GTFS-RT muy atrasado | Alta | El feed de predicciones tiene más de {$FEED_AGE_CRIT_S} s en 2 lecturas seguidas de la sonda (una por minuto). | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Capa D: feed GTFS-RT no alcanzable | Alta | La sonda no pudo descargar el feed de tiempo real. | — |
| Disponibilidad del feed bajo el SLO (R6) | Alta | En los últimos 30 días, el feed GTFS-RT se descargó bien en menos del {$AVAILABILITY_SLO_PCT} % de los minutos del horario de servicio (`availability_pct`). | — |
| Capa D: sonda sin datos | Alta | 5 min sin datos de gtfs.probe. | Server DOWN!!! |
| GTFS estático por vencer | Alta | Quedan {$MACDT.CAL.DIAS.WARN} días o menos de calendario. | — |
| Capa D: ventana operativa no derivable | Alta | No se pudo calcular el horario de servicio desde el GTFS. | — |
| Cobertura GPS crítica | Alta | En horario, menos de {$GPS_COVERAGE_CRIT_PCT} % de vehículos con GPS fresco durante 5 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Completitud de predicciones crítica | Alta | En horario, completitud menor a {$TRIP_COMPLETENESS_CRIT_PCT} % durante 5 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| databus no publica el GTFS estático | Media | El feed.zip de databus no devuelve 200. | — |
| SIMOVI no sirve el GTFS estático | Media | La descarga del gtfs.zip de la fuente no devuelve 200. | — |
| Déficit de viajes | Media | En horario, faltan en el feed la mitad o más de los viajes programados durante 5 min. Se cierra al entrar a un hueco del horario. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Sin viajes activos |
| Feed GTFS-RT atrasado | Advertencia | El feed de predicciones tiene más de {$FEED_AGE_WARN_S} s en 2 lecturas seguidas de la sonda (una por minuto). | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Feed GTFS-RT muy atrasado |
| Cobertura GPS baja | Advertencia | En horario, menos de {$GPS_COVERAGE_WARN_PCT} % de vehículos con GPS fresco durante 5 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Cobertura GPS crítica |
| Completitud de predicciones baja | Advertencia | En horario, completitud menor a {$TRIP_COMPLETENESS_WARN_PCT} % durante 5 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Completitud de predicciones crítica |
| Más viajes que el máximo programado | Información | Más viajes en el feed que el máximo del horario durante 5 min. Contexto, no falla: con atrasos o adelantos se solapan viajes. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Sin viajes activos (aviso) | Información | En horario y con viajes programados, {$SIN_VIAJES.AVISO} (3 min) sin viajes en el feed. Suele ser un bus que terminó su viaje antes de la hora del horario. Se cierra cuando empieza un viaje, al entrar a un hueco del horario o fuera de horario. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Sin viajes activos |
| Sin viajes activos | Advertencia | En horario y con viajes programados, {$SIN_VIAJES.WARN} (5 min) sin viajes en el feed. Se cierra cuando empieza un viaje, al entrar a un hueco del horario o fuera de horario. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos, Sin viajes activos sostenido |
| Capa D: la sonda no tiene el horario | Advertencia | Durante 5 min, gtfs.probe no puede usar el horario que guarda macdt.window (falta o tiene más de 600 s). Mientras tanto `gtfs.gate` y `gtfs.s_t` valen 0 y no se abren las alertas que dependen del horario de servicio. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| Sospecha de relleno de timestamps | Advertencia | En horario, más de {$MACDT.TSFILL.WARN} % de vehículos con la hora del encabezado durante 10 min. | Capa D: feed GTFS-RT no alcanzable, Capa D: sonda sin datos |
| El GTFS que publica databus está desactualizado | Advertencia | SIMOVI publica una versión del GTFS estático más nueva que la que tiene databus (desfase mayor a {$STATIC_FEED_LAG_WARN_S} s) durante {$STATIC_FEED_LAG_WINDOW}. | databus no publica el GTFS estático, SIMOVI no sirve el GTFS estático |

## Macros

Para que un cambio sobreviva a la siguiente importación, sobrescribir la macro en el host: *Data collection → Hosts → host → Macros → Inherited and host macros → Change*.

| Macro | Valor por defecto | Qué controla |
| --- | --- | --- |
| `{$AVAILABILITY_SLO_PCT}` | `99` | R6: disponibilidad mínima del feed GTFS-RT en horario de servicio, ventana de 30 días. 99 % de 339,1 h al mes deja un presupuesto de error de 203,5 min. |
| `{$CELERY.CONSUMERS.MIN:"celery"}` | `0` | Cola por defecto de Celery `celery`: ningún worker de databus la lee. Mantiene cerrada la alerta *no worker listening* de `simovilab-celery` solo para esa cola. |
| `{$DB.SESSION}` | `databus` | Sesión del Agent 2 (simovilab-plugins.conf) y nombre de la base PostgreSQL que usa simovilab-database en el mismo host. |
| `{$MACDT.CAL.DIAS.WARN}` | `7` | Días de anticipación para avisar que vence el calendario del GTFS. |
| `{$TRIP_COMPLETENESS_CRIT_PCT}` | `80` | Completitud mínima de predicciones (nivel crítico, %). |
| `{$TRIP_COMPLETENESS_WARN_PCT}` | `90` | Completitud mínima de predicciones antes de avisar (%). |
| `{$LOAD_RATIO_CAP}` | `1.2` | Tope de ρ (carga de la flota). |
| `{$MACDT.STALE_S}` | `60` | Segundos para contar como fresca una posición. Igual a TELEMETRY_GRACE_S de databus. |
| `{$MACDT.TSFILL.WARN}` | `50` | % de vehículos con la hora del encabezado que se considera relleno. |
| `{$FEED_AGE_CRIT_S}` | `70` | Edad máxima del feed de predicciones antes de la alerta alta (bajo los 75 s que tolera infobus). |
| `{$FEED_AGE_WARN_S}` | `45` | Edad máxima del feed de predicciones antes de avisar (3 ciclos de 15 s). |
| `{$GPS_COVERAGE_CRIT_PCT}` | `70` | % de GPS fresco bajo el que se activa F_crit (3 ciclos) y la alerta alta. |
| `{$GPS_COVERAGE_WARN_PCT}` | `85` | % de GPS fresco bajo el que se avisa. Sobre este valor se libera F_crit. |
| `{$STATIC_FEED_LAG_WINDOW}` | `25h` | Tiempo máximo que databus puede servir un GTFS estático más viejo que el de SIMOVI (1 h para detectar el cambio + 24 h hasta la siguiente exportación). |
| `{$STATIC_FEED_LAG_WARN_S}` | `0` | Desfase permitido (s) entre la fecha de versión de SIMOVI y la de databus. Las dos fechas son el mismo `Last-Modified` de SIMOVI, así que con la misma versión el desfase es 0 exacto. |
| `{$SIN_VIAJES.AVISO}` | `3m` | Tiempo con viajes programados y ninguno en curso para "Sin viajes activos (aviso)" (Información). Debe ser menor que `{$SIN_VIAJES.WARN}`. |
| `{$SIN_VIAJES.WARN}` | `5m` | Lo mismo, para "Sin viajes activos" (Advertencia). Debe estar entre `{$SIN_VIAJES.AVISO}` y `{$SIN_VIAJES.DISASTER}`. |
| `{$SIN_VIAJES.DISASTER}` | `10m` | Lo mismo, para "Sin viajes activos sostenido" (Desastre). |

## Dashboard

- **Operación databus → Operación** (29 widgets): *Horario de servicio*, *Huecos sin buses programados*, *Vehículos del feed: edad de la posición GPS (ahora − timestamp)*, *Horario de operación*, *Viajes en el feed (V_trips)*, *Viajes máximos programados*, *Viajes programados ahora*, *Carga de transporte (ρ)*, *Viajes sin paradas por delante*, *Vehículos en el feed*, *Con GPS fresco*, *Con GPS viejo*, *Sin timestamp*, *Cobertura GPS % (V_gps)*, *Umbral de GPS fresco*, *Edad máxima del GPS*, *Edad p95 del GPS*, *Edad del feed (V_age)*, *Desfase del GTFS estático (SIMOVI − databus)*, *Completitud predicciones %*, *Completitud posiciones %*, *Días de vigencia del GTFS*, *Viajes en el feed vs programados y máximo*, *Vehículos del feed por estado del GPS*, *Carga de transporte (ρ)*, *Edad de la posición GPS*, *Edad del feed GTFS-RT*, *GTFS estático publicado por SIMOVI (versión · días)*, *GTFS estático vigente en databus (versión · días)*

## Ítems

<details>
<summary>51 ítems</summary>

| Nombre | Clave | Tipo | Unidades |
| --- | --- | --- | --- |
| GTFS estático publicado por databus | `databus.static` | Agente (activo) | — |
| databus: versión vigente del estático (raw) | `pgsql.custom.query["{$DB.SESSION}",,,,databus_static]` | Agente (activo) | — |
| databus: antigüedad del estático | `databus.static.age_s` | Dependiente | s |
| databus: desfase del estático frente a la fuente | `static_feed_lag_s` | Calculado | s |
| databus: fecha de la versión vigente del estático | `databus.static.lm` | Dependiente | unixtime |
| databus: versión vigente del estático (texto) | `databus.static.version_texto` | Dependiente | — |
| databus: código HTTP del estático | `databus.static.http` | Dependiente | — |
| databus: lectura del estático correcta | `databus.static.ok` | Dependiente | — |
| V_completeness de predicciones | `trip_completeness_pct` | Dependiente | — |
| V_completeness de posiciones | `gtfs.completeness_vp_pct` | Dependiente | — |
| Edad máxima de la posición GPS | `gtfs.data_age_max_s` | Dependiente | s |
| Calibrar el --stale contra la cadencia real | `gtfs.data_age_p95_s` | Dependiente | — |
| V_age del publicador de predicciones | `feed_age_s` | Dependiente | s |
| V_age del publicador de posiciones | `gtfs.feed_age_vp_s` | Dependiente | s |
| Raíz del árbol de alertas | `gtfs.fetch_ok` | Dependiente | — |
| Latencia del endpoint de predicciones | `gtfs.fetch_tu_ms` | Dependiente | ms |
| Latencia del endpoint de posiciones | `gtfs.fetch_vp_ms` | Dependiente | ms |
| gtfs-Maestro | `gtfs.probe[{$MACDT.STALE_S}]` | Agente (activo) | — |
| Umbral de GPS fresco usado por la sonda | `gtfs.stale_s` | Dependiente | s |
| Sospecha de relleno de timestamps | `gtfs.ts_igual_header_pct` | Dependiente | — |
| Tabla de vehículos del feed (HTML) | `gtfs.vehiculos_html` | Dependiente | — |
| Edad de la posición GPS por vehículo | `gtfs.vehiculos_texto` | Dependiente | — |
| Vehículos con GPS fresco | `gtfs.v_gps_frescos` | Dependiente | — |
| V_gps. Entrada de F_crit | `gps_coverage_pct` | Dependiente | — |
| Vehículos sin timestamp | `gtfs.v_gps_sin_ts` | Dependiente | — |
| Vehículos con GPS viejo | `gtfs.v_gps_viejos` | Dependiente | — |
| V_trips. Entrada de F_load y G_load | `active_trips` | Dependiente | — |
| Compuerta de servicio (sonda) | `gtfs.gate` | Dependiente | — |
| Viajes programados en el minuto (sonda) | `gtfs.s_t` | Dependiente | — |
| La sonda tiene el horario | `gtfs.horario_ok` | Dependiente | — |
| Edad del horario que usa la sonda | `gtfs.horario_edad_s` | Dependiente | s |
| Viajes sin paradas por delante | `gtfs.v_trips_sin_paradas` | Dependiente | — |
| Denominador real de V_gps | `gtfs.v_vehicles` | Dependiente | — |
| Calendar age | `macdt.cal_dias_vigencia` | Dependiente | — |
| Schedule | `in_service_window` | Dependiente | — |
| Horario de servicio (texto) | `macdt.horario_texto` | Dependiente | — |
| Huecos sin buses programados (texto) | `macdt.huecos_texto` | Dependiente | — |
| scheduled slot | `macdt.hueco_programado` | Dependiente | — |
| static_zip_age | `macdt.static_zip_age_s` | Dependiente | — |
| SIMOVI: fecha de la versión del GTFS estático | `macdt.static_zip_lm` | Dependiente | unixtime |
| SIMOVI: versión del GTFS estático (texto) | `macdt.static_zip_version_texto` | Dependiente | — |
| SIMOVI: código HTTP del GTFS estático | `macdt.static_zip_http` | Dependiente | — |
| Scheduled trips | `macdt.s_t` | Dependiente | — |
| Max trips | `max_concurrent_trips` | Dependiente | — |
| macd-Maestro | `macdt.window` | Agente (activo) | — |
| Raíz del árbol de la ventana | `macdt.window_ok` | Dependiente | — |
| Horario leído del respaldo de databus | `macdt.window_respaldo` | Dependiente | — |
| Calculo de p | `load_ratio` | Calculado | — |
| ρ p95 de 1 h (para MACDT) | `load_ratio_1h` | Calculado | — |
| Feed disponible en el minuto de servicio (entrada de R6) | `availability_up` | Dependiente | — |
| Disponibilidad del feed en horario de servicio (availability_pct) | `availability_pct` | Calculado | % |

</details>

## Notas

- **ρ (`load_ratio`)** es `V_trips ÷ máximo de viajes programados`, con tope `{$LOAD_RATIO_CAP}`. El bucle MACDT lo lee cada minuto para adaptar el umbral de latencia de infobus.
- **`{$MACDT.STALE_S}` debe coincidir con `TELEMETRY_GRACE_S` de databus** (60 s). Si difiere, V_gps cuenta vehículos como frescos o viejos con una regla distinta a la del propio databus.
- **Relleno de timestamps:** databus rellena `vehicle.timestamp` con la hora del encabezado a propósito; la sonda lo cuenta como fresco solo si `vehicle.timestamp >= header.timestamp`. Ver [README-gtfsrt_probe](README-gtfsrt_probe.md).
- **Compuerta de servicio medida por la sonda:** `macdt.window` y `gtfs.probe` corren una vez por minuto en segundos distintos, así que `in_service_window` y `macdt.s_t` pueden llegar hasta 1 min tarde respecto a `active_trips`. En los primeros segundos de un hueco del horario, las alertas de viajes podrían abrirse con el S(t) del minuto anterior, y al inicio y al final del día las demás alertas con compuerta podrían usar la compuerta del minuto anterior. Por eso `macdt.window` guarda el horario completo del día, minuto a minuto, en `/tmp/simovilab-horario.json`, y la sonda busca en él su propio minuto (`gtfs.gate`, `gtfs.s_t`). La edad del archivo no corre el resultado; con más de 600 s la sonda deja de usarlo y se abre "Capa D: la sonda no tiene el horario".

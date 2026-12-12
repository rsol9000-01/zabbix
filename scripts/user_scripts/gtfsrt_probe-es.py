#!/usr/bin/env python3
"""
Sonda GTFS-RT para MACDT (resuelve H6).

Lee los feeds .pb que databus publica y calcula las variables de la Capa D de
MACDT sin depender de endpoints que no existen en el codigo.
Imprime UN objeto JSON: usenlo como item maestro (UserParameter ejecutado por el
Agent2 dentro de la red) y cuelguen items dependientes con JSONPath.

Por que dos edades y no una (hallazgo del codigo de databus, schedule_engine/builders.py):
  - header.timestamp es la hora en que Celery Beat construyo el archivo (cada 15 s).
    Mide si el PUBLICADOR esta vivo, no si los vehiculos reportan.
  - entity.vehicle.timestamp viene del ultimo dato de posicion; si el vehiculo no lo trae,
    databus lo reemplaza por la hora de construccion. Un feed sin telemetria real puede
    parecer fresco. Por eso se reporta ts_igual_header_pct como alarma heuristica.
  - Regla del relleno: databus escribe primero la hora del encabezado y despues la
    hora rellenada del vehiculo, con llamadas separadas al mismo reloj en segundos
    enteros. Una hora rellenada es igual al encabezado o 1 s posterior, nunca anterior.
    La telemetria real siempre es anterior o igual. Un vehiculo cuenta como relleno si
    su hora es igual o posterior a la del encabezado. La regla anterior (1 s hacia
    cualquier lado) marcaba buses reales que reportan cada 2 s. Requiere relojes
    sincronizados por NTP.

Por que --stale 60 y no 90: databus considera vigente la telemetria de un vehiculo
hasta TELEMETRY_GRACE_S = 60 s (runs/domain/detection/thresholds.py). Con 90 s el
monitoreo reportaria mejor salud que la que el propio databus cree tener.

Por que --host-header: en el compose de produccion, Django valida ALLOWED_HOSTS.
Al llamar al contenedor por su nombre de red el Host no esta en la lista y Django
responde 400 DisallowedHost. Con --host-header se conecta al contenedor pero se
envia el Host que el despliegue ya acepta, sin pedir cambios en databus.

Uso:
  python3 gtfsrt_probe.py --base http://orchestrator:8000/feed/realtime \
                          --host-header databus.ucr.ac.cr --stale 60
  python3 gtfsrt_probe.py --vp-file vp.pb --tu-file tu.pb      # prueba offline

Dependencias: requests, gtfs-realtime-bindings
"""
import argparse
import html
import json
import sys
import time

from google.transit import gtfs_realtime_pb2 as pb

BASE = "https://databus.ucr.ac.cr/feed/realtime"


# ---------------------------------------------------------------------------
# Calcular un porcentaje y evitar la división por cero
# ---------------------------------------------------------------------------
def _pct(n, d):
    return round(100.0 * n / d, 2) if d else None


# ---------------------------------------------------------------------------
# Obtener un cuantil mediante el rango más cercano
# ---------------------------------------------------------------------------
def _quantil(vals, q):
    if not vals:
        return None
    v = sorted(vals)
    return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]


# ---------------------------------------------------------------------------
# Convertir una edad en segundos a una descripción legible
# ---------------------------------------------------------------------------
def _edad_txt(seg):
    """12 -> '12 s'; 754 -> '12 min'; 36012 -> '10 h 0 min'."""
    seg = int(round(seg))
    if seg < 120:
        return "%d s" % seg
    if seg < 3600:
        return "%d min" % (seg // 60)
    return "%d h %d min" % (seg // 3600, (seg % 3600) // 60)


# ---------------------------------------------------------------------------
# Clasificar y ordenar los vehículos según la antigüedad de su posición
# ---------------------------------------------------------------------------
def _vehiculos(vp, ahora, stale_s, paradas=None):
    """Edad de la posicion de cada vehiculo (ahora - timestamp): primero sin hora, luego viejos, luego frescos.

    estado: fresco (<= stale_s), viejo (> stale_s o en el futuro), sin_ts (sin hora).
    """
    lista = []
    for e in vp.entity:
        if not e.HasField("vehicle"):
            continue
        v = e.vehicle
        edad = round(ahora - v.timestamp, 1) if v.timestamp else None
        if edad is None:
            estado = "sin_ts"
        elif 0 <= edad <= stale_s:
            estado = "fresco"
        else:
            estado = "viejo"
        # -------------------------------------------------------------------
        # Identificar si hay coordenadas y estimar el origen de la marca horaria
        # -------------------------------------------------------------------
        if not v.timestamp:
            origen = None
        elif vp.header.timestamp and v.timestamp >= vp.header.timestamp:
            origen = "posible_databus"
        else:
            origen = "bus"
        lista.append({"id": v.vehicle.id or e.id, "viaje": v.trip.trip_id, "ts": int(v.timestamp) or None,
                      "edad_s": edad, "estado": estado,
                      "posicion": v.HasField("position") and v.position.HasField("latitude")
                                  and v.position.HasField("longitude"),
                      "hora_origen": origen,
                      "paradas_por_delante": (paradas or {}).get(v.trip.trip_id)})
    orden = {"sin_ts": 0, "viejo": 1, "fresco": 2}
    lista.sort(key=lambda x: (orden[x["estado"]], -abs(x["edad_s"] or 0)))
    return lista


# ---------------------------------------------------------------------------
# Calcular métricas de los feeds GTFS-RT y devolverlas como datos estructurados
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Resumir las edades y los estados de los vehículos en una línea
# ---------------------------------------------------------------------------
def _vehiculos_texto(lista):
    """Una linea legible para el dashboard: 'unit-02: 10 h 3 min (viejo) · unit-01: 12 s'."""
    if not lista:
        return "Sin veh\u00edculos en el feed"
    partes = []
    for x in lista:
        if x["edad_s"] is None:
            partes.append("%s: sin hora" % x["id"])
        elif x["edad_s"] < 0:
            partes.append("%s: hora en el futuro" % x["id"])
        else:
            partes.append("%s: %s%s" % (x["id"], _edad_txt(x["edad_s"]), "" if x["estado"] == "fresco" else " (viejo)"))
        if not x["posicion"]:
            partes[-1] += " [sin posici\u00f3n]"
        if x["hora_origen"] == "posible_databus":
            partes[-1] += " [hora de databus?]"
    return " \u00b7 ".join(partes)


# ---------------------------------------------------------------------------
# Formatear una marca temporal según la hora local del agente
# ---------------------------------------------------------------------------
def _hora_txt(ts, ahora):
    """Hora local del agente (TZ del contenedor): '9:41 p.m.'; si no es de hoy, '05/11 11:38 a.m.'."""
    t, h = time.localtime(ts), time.localtime(ahora)
    hora = "%d:%02d %s" % ((t.tm_hour % 12) or 12, t.tm_min, "a.m." if t.tm_hour < 12 else "p.m.")
    if (t.tm_year, t.tm_yday) != (h.tm_year, h.tm_yday):
        hora = "%02d/%02d %s" % (t.tm_mday, t.tm_mon, hora)
    return hora


_ESTADO = {"fresco": ("fresco", "#2E7D32"), "viejo": ("viejo", "#E65100"), "sin_ts": ("sin hora", "#C62828")}


# ---------------------------------------------------------------------------
# Construir la tabla HTML de vehículos para el widget de Zabbix
# ---------------------------------------------------------------------------
def _vehiculos_html(lista, ahora, stale_s):
    """Tabla HTML para el widget Item history de Zabbix (columna en modo HTML)."""
    esc = lambda x: html.escape(str(x))
    td = 'style="padding:3px 10px;border-bottom:1px solid #8884;overflow-wrap:anywhere"'
    tdn = 'style="padding:3px 10px;border-bottom:1px solid #8884;white-space:nowrap"'
    cab = ('<div style="margin-bottom:4px">Umbral de GPS fresco: <b>%d s</b> (macro {$MACDT.STALE_S})'
           ' \u00b7 consultado a las %s</div>' % (stale_s, _hora_txt(ahora, ahora)))
    if not lista:
        return cab + "<div>Sin veh\u00edculos en el feed</div>"
    filas = []
    for x in lista:
        if x["edad_s"] is None:
            edad = "\u2014"
        elif x["edad_s"] < 0:
            edad = "hora en el futuro"
        else:
            edad = _edad_txt(x["edad_s"])
        nombre, color = _ESTADO[x["estado"]]
        p = x["paradas_por_delante"]
        filas.append("<tr>" + "".join("<td %s>%s</td>" % (td if k == 1 else tdn, c) for k, c in enumerate((
            "<b>%s</b>" % esc(x["id"]), esc(x["viaje"] or "\u2014"),
            "s\u00ed" if x["posicion"] else '<span style="color:#C62828;font-weight:bold">no</span>',
            _hora_txt(x["ts"], ahora) if x["ts"] else "\u2014",
            {"bus": "del bus", None: "\u2014"}.get(x["hora_origen"], '<span style="color:#E65100;font-weight:bold">posible hora de databus</span>'),
            edad,
            '<span style="background:%s;color:#fff;padding:1px 8px;border-radius:8px">%s</span>' % (color, nombre),
            "\u2014" if p is None else p))) + "</tr>")
    th = 'style="text-align:left;padding:3px 10px;border-bottom:2px solid #8888;white-space:nowrap"'
    cols = ("Veh\u00edculo", "Viaje", "Posici\u00f3n", "\u00daltima hora reportada", "Origen de la hora", "Edad", "Estado",
            "Paradas por delante")
    return (cab + '<table style="border-collapse:collapse;width:100%%"><tr>%s</tr>%s</table>'
            % ("".join("<th %s>%s</th>" % (th, c) for c in cols), "".join(filas)))


def calcular(vp_bytes, tu_bytes, ahora, stale_s=60):
    vp, tu = pb.FeedMessage(), pb.FeedMessage()
    vp.ParseFromString(vp_bytes)
    tu.ParseFromString(tu_bytes)

    veh = [e.vehicle for e in vp.entity if e.HasField("vehicle")]
    tus = [e.trip_update for e in tu.entity if e.HasField("trip_update")]

    # -----------------------------------------------------------------------
    # Medir la antigüedad de la telemetría y contar los vehículos por estado
    # -----------------------------------------------------------------------
    edades = [ahora - v.timestamp for v in veh if v.timestamp]
    frescos = sum(1 for v in veh if v.timestamp and 0 <= ahora - v.timestamp <= stale_s)
    # -----------------------------------------------------------------------
    # Contar como antiguos los tiempos futuros y los viajes aún abiertos
    # -----------------------------------------------------------------------
    viejos = sum(1 for v in veh if v.timestamp and not (0 <= ahora - v.timestamp <= stale_s))
    sin_ts = sum(1 for v in veh if not v.timestamp)
    # -----------------------------------------------------------------------
    # Detectar viajes que siguen publicados aunque no tengan paradas pendientes
    # -----------------------------------------------------------------------
    sin_paradas = sum(1 for t in tus if len(t.stop_time_update) == 0)
    # -----------------------------------------------------------------------
    # Asociar cada vehículo con las paradas pendientes de su viaje
    # -----------------------------------------------------------------------
    paradas = {t.trip.trip_id: len(t.stop_time_update) for t in tus if t.trip.trip_id}
    lista = _vehiculos(vp, ahora, stale_s, paradas)
    igual_header = sum(1 for v in veh if v.timestamp and v.timestamp >= vp.header.timestamp)

    # -----------------------------------------------------------------------
    # Verificar los campos obligatorios de cada registro de posición
    # -----------------------------------------------------------------------
    def completo_vp(v):
        return bool(v.trip.trip_id) and v.position.HasField("latitude") and v.position.HasField("longitude") \
            and v.timestamp > 0

    # -----------------------------------------------------------------------
    # Verificar los campos obligatorios de cada actualización de viaje
    # -----------------------------------------------------------------------
    def completo_tu(t):
        return bool(t.trip.trip_id) and len(t.stop_time_update) > 0

    return {
        "ts_sonda": int(ahora),
        "stale_s": stale_s,
        # -------------------------------------------------------------------
        # Medir la antigüedad de publicación de ambos feeds
        # -------------------------------------------------------------------
        "feed_age_vp_s": ahora - vp.header.timestamp if vp.header.timestamp else None,
        "feed_age_tu_s": ahora - tu.header.timestamp if tu.header.timestamp else None,
        # -------------------------------------------------------------------
        # Resumir la carga operativa publicada en los feeds
        # -------------------------------------------------------------------
        "v_trips": len(tus),
        "v_vehicles": len(veh),
        # -------------------------------------------------------------------
        # Resumir la frescura de la telemetría de los vehículos
        # -------------------------------------------------------------------
        "data_age_p50_s": _quantil(edades, 0.50),
        "data_age_p95_s": _quantil(edades, 0.95),
        "data_age_max_s": max(edades) if edades else None,
        # -------------------------------------------------------------------
        # Calcular la proporción de vehículos con posición GPS reciente
        # -------------------------------------------------------------------
        "v_gps_pct": _pct(frescos, len(veh)),
        "v_gps_frescos": frescos,
        "v_gps_viejos": viejos,
        "v_gps_sin_ts": sin_ts,
        "v_trips_sin_paradas": sin_paradas,
        # -------------------------------------------------------------------
        # Entregar el detalle de antigüedad, posición y estado por vehículo
        # -------------------------------------------------------------------
        "vehiculos": lista,
        "vehiculos_texto": _vehiculos_texto(lista),
        "vehiculos_html": _vehiculos_html(lista, ahora, stale_s),
        # -------------------------------------------------------------------
        # Estimar el porcentaje de marcas de vehículo iguales al encabezado
        # -------------------------------------------------------------------
        "ts_igual_header_pct": _pct(igual_header, len(veh)),
        # -------------------------------------------------------------------
        # Calcular la proporción de registros con los campos obligatorios
        # -------------------------------------------------------------------
        "v_completeness_vp_pct": _pct(sum(completo_vp(v) for v in veh), len(veh)),
        "v_completeness_tu_pct": _pct(sum(completo_tu(t) for t in tus), len(tus)),
    }


# ---------------------------------------------------------------------------
# Evaluar la compuerta de servicio y S(t) en el minuto de la propia sonda
# ---------------------------------------------------------------------------
DOW = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _compuerta(ruta, max_edad_s, ahora):
    """Compuerta (1 dentro de la ventana de servicio, 0 fuera) y viajes programados en este minuto.

    Lee el horario del día que guarda macdt.window (gtfs_service_profile.py
    --cache-horario). El archivo tiene el día completo, minuto a minuto, así que su
    edad no corre el resultado: el minuto sale del reloj de la sonda, el mismo
    instante de active_trips. Mismas reglas que gtfs_service_profile.py --now.
    Si el archivo falta, no se puede leer o es más viejo que max_edad_s, devuelve
    horario_ok=0 con gate=0 y s_t=0: las alertas de "sin viajes" quedan en silencio
    en vez de usar un horario viejo.
    """
    import datetime
    out = {"horario_ok": 0, "horario_edad_s": None, "gate": 0, "s_t": 0}
    try:
        with open(ruta) as fh:
            h = json.load(fh)
        edad = round(ahora - h["generado_epoch"], 1)
        out["horario_edad_s"] = edad
        if edad > max_edad_s or edad < -60:
            return out
        dt = datetime.datetime.fromtimestamp(ahora)
        m = dt.hour * 60 + dt.minute
        dentro = DOW[dt.weekday()] in h["dias"] and h["inicio_min"] <= m <= h["fin_min"]
        out.update({
            "horario_ok": 1,
            "gate": 1 if dentro else 0,
            "s_t": h["programado_por_minuto"].get(str(m), 0) if dentro else 0,
            "s_t_minuto": "%02d:%02d" % (dt.hour, dt.minute),
        })
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# Crear una sesión HTTP para reutilizar la conexión entre descargas
# ---------------------------------------------------------------------------
def _sesion(host_header=None):
    """Una sola sesion HTTP para que las dos descargas reusen la conexion TCP.

    Sin esto la PRIMERA descarga paga DNS y el saludo TCP y la segunda no, con lo
    que las dos latencias no son comparables (medido: 848 ms contra 12 ms).
    """
    import requests
    s = requests.Session()
    if host_header:
        s.headers.update({"Host": host_header})
    return s


# ---------------------------------------------------------------------------
# Descargar un recurso y medir su latencia
# ---------------------------------------------------------------------------
def _get(sesion, url, timeout):
    t0 = time.time()
    r = sesion.get(url, timeout=timeout)
    r.raise_for_status()
    return r.content, round((time.time() - t0) * 1000, 1)


# ---------------------------------------------------------------------------
# Obtener los feeds, calcular sus métricas e imprimir un objeto JSON
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--host-header", dest="host_header",
                    help="Host a enviar; usar un valor que este en ALLOWED_HOSTS de databus")
    ap.add_argument("--stale", type=int, default=60)
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--no-warmup", dest="no_warmup", action="store_true",
                    help="no descartar la primera peticion (deja las latencias sin calentar)")
    ap.add_argument("--vp-file")
    ap.add_argument("--tu-file")
    ap.add_argument("--horario", metavar="RUTA",
                    help="horario guardado por macdt.window (gtfs_service_profile.py --cache-horario); "
                         "agrega gate, s_t y horario_ok evaluados en el minuto de la propia sonda")
    ap.add_argument("--horario-max-edad", dest="horario_max_edad", type=float, default=600,
                    help="segundos a partir de los cuales el horario guardado es demasiado viejo (600 por defecto)")
    a = ap.parse_args()
    try:
        if a.vp_file and a.tu_file:
            vp, tu = open(a.vp_file, "rb").read(), open(a.tu_file, "rb").read()
            lat = {}
        else:
            ses = _sesion(a.host_header)
            calentado = 0
            if not a.no_warmup:
                # -------------------------------------------------------------------
                # Abrir la conexión antes de medir y descartar la solicitud inicial
                # -------------------------------------------------------------------
                try:
                    _get(ses, f"{a.base}/trip_updates.pb", a.timeout)
                    calentado = 1
                except Exception:
                    calentado = 0
            vp, l1 = _get(ses, f"{a.base}/vehicle_positions.pb", a.timeout)
            tu, l2 = _get(ses, f"{a.base}/trip_updates.pb", a.timeout)
            lat = {"fetch_vp_ms": l1, "fetch_tu_ms": l2, "warmup": calentado}
        out = {"fetch_ok": 1, **lat, **calcular(vp, tu, time.time(), a.stale)}
    except Exception as e:
        # -------------------------------------------------------------------
        # Reportar el fallo de descarga como una métrica de disponibilidad
        # -------------------------------------------------------------------
        out = {"fetch_ok": 0, "error": str(e)[:200], "ts_sonda": int(time.time())}
    # -----------------------------------------------------------------------
    # Agregar la compuerta de servicio y S(t) de este mismo instante
    # -----------------------------------------------------------------------
    if a.horario:
        out.update(_compuerta(a.horario, a.horario_max_edad, time.time()))
    print(json.dumps(out))
    sys.exit(0)


if __name__ == "__main__":
    main()
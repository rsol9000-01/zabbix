#!/usr/bin/env python3
"""
Exporta por la API de Zabbix todo lo que hace falta para recalcular la tabla
de ejemplo de MACDT (lámina 27): macros (plantilla y host), valores actuales,
la última calibración, la distribución de A(t) y de la latencia p95 en 7 días,
y la tabla theta_warn para cada A(t) representativo y de 0 a N buses en ruta.

Solo lee. No escribe macros, historial ni trappers.

Se corre dentro del contenedor macdt-loop (ya tiene credenciales y variables):
  docker cp exportar_macdt.py macdt-loop:/tmp/
  docker exec macdt-loop python3 /tmp/exportar_macdt.py > macdt_export.txt
  docker exec macdt-loop python3 /tmp/exportar_macdt.py --dias 14   # otra ventana
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, "/")
import macdt_loop as m  # noqa: E402


def pct(vals, p):
    """Percentil p (0-100) por interpolación lineal."""
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * p / 100.0
    i = int(k)
    j = min(i + 1, len(s) - 1)
    return s[i] + (s[j] - s[i]) * (k - i)


def resumen(vals):
    if not vals:
        return "sin datos"
    return (f"n={len(vals)}  min={min(vals):.1f}  p05={pct(vals, 5):.1f}  p25={pct(vals, 25):.1f}  "
            f"p50={pct(vals, 50):.1f}  p75={pct(vals, 75):.1f}  p95={pct(vals, 95):.1f}  max={max(vals):.1f}")


def franja(clock):
    """Clasifica un instante en la hora local del contenedor (TZ)."""
    t = time.localtime(clock)
    if t.tm_wday >= 5:
        return "fin de semana"
    minuto = t.tm_hour * 60 + t.tm_min
    return "L-V en horario (06:20-21:58)" if 6 * 60 + 20 <= minuto <= 21 * 60 + 58 else "L-V fuera de horario"


def texto_item(z, host, clave):
    r = z.call("item.get", {"host": host, "filter": {"key_": clave},
                            "output": ["lastvalue", "lastclock"]})
    if not r:
        return "(no existe)"
    return f"{r[0]['lastvalue']}  [{time.strftime('%F %T', time.localtime(int(r[0]['lastclock'] or 0)))}]"


def macros_de(z, nombre, es_host):
    if es_host:
        h = z.call("host.get", {"filter": {"host": [nombre]}, "output": ["hostid"]})
    else:
        h = z.call("template.get", {"filter": {"host": [nombre]}, "output": ["templateid"]})
    if not h:
        return {}
    hid = h[0]["hostid" if es_host else "templateid"]
    return {x["macro"]: x["value"] for x in z.call("usermacro.get", {"hostids": hid, "output": ["macro", "value"]})}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=int, default=7)
    a = ap.parse_args()

    z = m.Zabbix(m.API_URL, m.API_USER, m.API_PASS)
    hasta = int(time.time())
    desde = hasta - a.dias * 86400

    print(f"# Exportación MACDT  {time.strftime('%F %T %Z')}  ventana {a.dias} días")
    print(f"# hosts: databus={m.HOST_DATABUS}  infobus={m.HOST_INFOBUS}  TZ={os.environ.get('TZ')}")

    # 1. Macros: plantilla y host (el host manda sobre la plantilla)
    print("\n## 1. Macros (plantilla -> host)")
    for tpl, host in ((m.TPL_INFOBUS, m.HOST_INFOBUS), (m.TPL_DATABUS, m.HOST_DATABUS)):
        mt, mh = macros_de(z, tpl, False), macros_de(z, host, True)
        print(f"### {tpl} / {host}")
        for k in sorted(set(mt) | set(mh)):
            if any(s in k for s in ("MACDT", "LATENCY", "RHO", "Q_")):
                ef = mh.get(k, mt.get(k))
                print(f"  {k:32} plantilla={mt.get(k, '-'):>8}  host={mh.get(k, '-'):>8}  -> vigente={ef}")

    # 2. Valores actuales
    print("\n## 2. Valores actuales")
    for host, claves in ((m.HOST_DATABUS, ["gtfs.v_trips", "macdt.v_trips_max", "p.calculated",
                                           "gtfs.v_gps_pct", "macdt.gate"]),
                         (m.HOST_INFOBUS, ["infobus.api.llegadas_p95_1h", "infobus.api.lat_p95_1h",
                                           "macdt.t_base", "macdt.t_warn"])):
        for k in claves:
            print(f"  {host:16} {k:30} {texto_item(z, host, k)}")
    print(f"  {m.HOST_INFOBUS:16} {'macdt.t_warn.eq':30} {texto_item(z, m.HOST_INFOBUS, 'macdt.t_warn.eq')}")

    # 3. Última calibración
    print("\n## 3. Última calibración")
    print(f"  macdt.calib       {texto_item(z, m.HOST_INFOBUS, 'macdt.calib')}")
    print(f"  macdt.calib.info  {texto_item(z, m.HOST_INFOBUS, 'macdt.calib.info')}")
    try:
        print("  calib.json:", json.dumps(json.load(open(m.CALIB_FILE)), ensure_ascii=False))
    except OSError:
        print("  calib.json: (no existe)")

    # 4. Distribución de A(t), latencia y buses en la ventana
    print(f"\n## 4. Distribución en {a.dias} días (hora local)")
    n_hist = m.historial(z, m.HOST_INFOBUS, "infobus.api.llegadas_p95_1h", desde, hasta)
    l_hist = m.historial(z, m.HOST_INFOBUS, "infobus.api.lat_p95_1h", desde, hasta)
    v_hist = m.historial(z, m.HOST_DATABUS, "gtfs.v_trips", desde, hasta)
    for nombre, h in (("A(t) llegadas_p95_1h", n_hist), ("latencia lat_p95_1h (ms)", l_hist),
                      ("buses gtfs.v_trips", v_hist)):
        print(f"### {nombre}")
        print(f"  total                          {resumen([v for _, v in h])}")
        for f in ("L-V en horario (06:20-21:58)", "L-V fuera de horario", "fin de semana"):
            print(f"  {f:30} {resumen([v for c, v in h if franja(c) == f])}")

    # 5. Tabla theta_warn: A(t) representativos x buses 0..N
    print("\n## 5. Tabla theta_warn = clamp(theta_base + F*(delta + beta*rho*theta_base), piso, techo), theta_base = b + m*A")
    mi = {**{k: float(v) for k, v in macros_de(z, m.TPL_INFOBUS, False).items() if _num(v)},
          **{k: float(v) for k, v in macros_de(z, m.HOST_INFOBUS, True).items() if _num(v)}}
    md = {**{k: float(v) for k, v in macros_de(z, m.TPL_DATABUS, False).items() if _num(v)},
          **{k: float(v) for k, v in macros_de(z, m.HOST_DATABUS, True).items() if _num(v)}}
    b, mm, d = mi["{$MACDT.B}"], mi["{$MACDT.M}"], mi["{$MACDT.DELTA}"]
    beta, f_crit = mi["{$MACDT.BETA}"], mi["{$MACDT.F_CRIT}"]
    piso, techo = mi["{$MACDT.T_FLOOR}"], mi["{$MACDT.T_RNF}"]
    cap = md.get("{$MACDT.RHO_CAP}", 1.2)
    n_max = m.leer_items(z, m.HOST_DATABUS, ["macdt.v_trips_max"])["macdt.v_trips_max"]["v"] or 4
    print(f"  b={b}  m={mm}  delta={d}  beta={beta}  k_gps={f_crit}  piso={piso}  techo={techo}  "
          f"N={n_max:g}  tope_rho={cap}")
    vals_a = [v for _, v in n_hist]
    filas_a = sorted({round(x) for x in ([min(vals_a), pct(vals_a, 25), pct(vals_a, 50),
                                          pct(vals_a, 75), pct(vals_a, 95), max(vals_a)] if vals_a else [])})
    print("  " + "A(t)".rjust(6) + "  theta_base" + "".join(f"   n={n} (F=1 / F={f_crit:g})" for n in range(int(n_max) + 1)))
    for a_t in filas_a:
        t_base = b + mm * a_t
        celdas = []
        for n in range(int(n_max) + 1):
            rho = min(n / n_max, cap)
            c1, _ = m.calcular_umbral(t_base, d, beta, rho, 1.0, piso, techo)
            c2, _ = m.calcular_umbral(t_base, d, beta, rho, f_crit, piso, techo)
            celdas.append(f"{c1:>8.1f} / {c2:<8.1f}")
        print(f"  {a_t:>6}  {t_base:>10.1f}  " + "  ".join(celdas))


def _num(v):
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


if __name__ == "__main__":
    main()
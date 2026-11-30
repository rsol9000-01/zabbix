#!/usr/bin/env python3
"""
Lista las aperturas reales de "Déficit de viajes" de un día, con su duración y
lo que pasaba en ese momento: viajes programados S(t) y viajes en el feed,
minuto a minuto, desde 6 min antes de abrir hasta 6 min después. Solo lee.

  docker cp eventos_deficit.py macdt-loop:/tmp/
  docker exec macdt-loop python3 /tmp/eventos_deficit.py 2026-11-27
"""
import sys
import time

sys.path.insert(0, "/")
import macdt_loop as m  # noqa: E402


def serie(z, claves, desde, hasta):
    for k in claves:
        try:
            return m.historial(z, m.HOST_DATABUS, k, desde, hasta)
        except RuntimeError:
            continue
    return []


def por_minuto(puntos, t0, t1):
    """Último valor de cada minuto entre t0 y t1."""
    out, i, v = [], 0, None
    for t in range(t0, t1 + 1, 60):
        while i < len(puntos) and puntos[i][0] <= t:
            v = puntos[i][1]
            i += 1
        out.append("-" if v is None else str(int(v)))
    return out


def main():
    dia = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y-%m-%d")
    t_dia = int(time.mktime(time.strptime(dia, "%Y-%m-%d")))
    z = m.Zabbix(m.API_URL, m.API_USER, m.API_PASS)
    trg = z.call("trigger.get", {"host": m.HOST_DATABUS, "filter": {"description": "Déficit de viajes"},
                                 "output": ["triggerid"]})[0]["triggerid"]
    ev = z.call("event.get", {"objectids": trg, "value": 1, "time_from": t_dia, "time_till": t_dia + 86399,
                              "output": ["eventid", "clock", "r_eventid"], "sortfield": ["clock"]})
    rec = {}
    ids = [e["r_eventid"] for e in ev if e["r_eventid"] != "0"]
    if ids:
        rec = {r["eventid"]: int(r["clock"]) for r in z.call("event.get", {"eventids": ids, "output": ["eventid", "clock"]})}
    st = serie(z, ["macdt.s_t"], t_dia - 900, t_dia + 87300)
    vt = serie(z, ["active_trips", "gtfs.v_trips"], t_dia - 900, t_dia + 87300)
    print(f"{dia}: {len(ev)} aperturas de Déficit de viajes")
    print("Columnas: minuto -6 ... minuto +6 respecto de la apertura")
    for e in ev:
        a = int(e["clock"])
        r = rec.get(e["r_eventid"])
        dur = f"{(r - a) / 60:.1f} min" if r else "abierta"
        t0 = a // 60 * 60 - 360
        print(f"\n{time.strftime('%H:%M:%S', time.localtime(a))}  duración {dur}")
        print("  S(t):    " + " ".join(f"{x:>2}" for x in por_minuto(st, t0, t0 + 720)))
        print("  feed:    " + " ".join(f"{x:>2}" for x in por_minuto(vt, t0, t0 + 720)))


if __name__ == "__main__":
    main()

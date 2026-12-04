#!/usr/bin/env python3
"""
Exporta, minuto a minuto, el umbral de MACDT y la latencia p95 que vigila,
con todas las variables que mueven el umbral, y resume por qué la latencia
lo superó.

Se corre DENTRO del contenedor macdt-loop (ya tiene las credenciales de la API
de Zabbix y el historial del bucle en /var/lib/macdt/history.jsonl):

  docker exec -i macdt-loop python3 - --desde "2026-12-03 06:00" < exportar_umbral.py > umbral.csv

  --desde / --hasta: hora de Costa Rica, "AAAA-MM-DD HH:MM" (por omisión: hoy desde 00:00 hasta ahora)

Salida: el CSV va a stdout (umbral.csv); el resumen sale en pantalla (stderr).

Columnas del CSV:
  hora            minuto (hora de Costa Rica)
  p95_ms          api_latency_p95_ms: latencia p95 de la última hora (lo que compara la alerta)
  p50_ciclo_ms    infobus.api.lat_p50: latencia mediana del ciclo de la sonda (lo instantáneo)
  A_inst          infobus.api.llegadas: llegadas en 5 h que devolvió la API en ese ciclo
  A_p95_1h        infobus.api.llegadas_p95_1h: la A(t) que usa MACDT
  n               active_trips: viajes en curso (srv-databus)
  rho             ρ que usó el bucle
  ventana         in_service_window que vio el bucle (1 en horario)
  k_gps           factor de GPS que aplicó el bucle
  theta_base      θ_base = b + m·A(t) (o la semilla si A(t) no estaba disponible)
  margen          θ_warn − θ_base: lo que el umbral deja por encima de lo normal
  theta_warn      umbral escrito en {$LATENCY_WARN_MS}
  recortado       1 si clamp lo limitó al piso o al techo
  p95_menos_base  p95 − θ_base: cuánto está la latencia por encima de lo normal
  exceso          p95 − θ_warn: positivo = latencia sobre el umbral
"""
import argparse
import csv
import datetime as dt
import json
import os
import statistics
import sys

import requests

CR = dt.timezone(dt.timedelta(hours=-6))
API_URL = os.environ.get("ZBX_API_URL", "http://zabbix-dashboard:8080/api_jsonrpc.php")
API_USER = os.environ.get("ZBX_API_USER", "")
API_PASS = os.environ.get("ZBX_API_PASS", "")
HOST_DATABUS = os.environ.get("MACDT_HOST_DATABUS", "Databus-host")
HOST_INFOBUS = os.environ.get("MACDT_HOST_INFOBUS", "Infobus-host")
HISTORY_FILE = os.path.join(os.environ.get("MACDT_STATE_DIR", "/var/lib/macdt"), "history.jsonl")

ITEMS = {
    HOST_INFOBUS: {"api_latency_p95_ms": "p95_ms", "infobus.api.lat_p50": "p50_ciclo_ms",
                   "infobus.api.llegadas": "A_inst", "infobus.api.llegadas_p95_1h": "A_p95_1h"},
    HOST_DATABUS: {"active_trips": "n"},
}


def err(*a):
    print(*a, file=sys.stderr, flush=True)


class Zabbix:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update({"Content-Type": "application/json-rpc"})
        tok = self.call("user.login", {"username": API_USER, "password": API_PASS}, auth=False)
        self.s.headers.update({"Authorization": f"Bearer {tok}"})

    def call(self, method, params, auth=True):
        r = self.s.post(API_URL, json={"jsonrpc": "2.0", "method": method, "params": params, "id": 1}, timeout=60)
        r.raise_for_status()
        d = r.json()
        if "error" in d:
            raise RuntimeError(f"{method}: {d['error'].get('data') or d['error'].get('message')}")
        return d["result"]


def minuto(ts):
    return int(ts) // 60 * 60


def leer_zabbix(z, t0, t1):
    filas = {}
    for host, claves in ITEMS.items():
        items = z.call("item.get", {"host": host, "filter": {"key_": list(claves)},
                                    "output": ["itemid", "key_", "value_type"]})
        encontrados = {i["key_"] for i in items}
        for k in set(claves) - encontrados:
            err(f"aviso: no encontré {k} en {host}")
        for it in items:
            col = claves[it["key_"]]
            hist = z.call("history.get", {"itemids": [it["itemid"]], "history": int(it["value_type"]),
                                          "time_from": t0, "time_till": t1, "sortfield": "clock",
                                          "sortorder": "ASC", "output": ["clock", "value"]})
            for h in hist:
                filas.setdefault(minuto(h["clock"]), {})[col] = float(h["value"])
    return filas


def leer_bucle(t0, t1):
    ciclos = {}
    try:
        with open(HISTORY_FILE) as f:
            for linea in f:
                try:
                    r = json.loads(linea)
                except ValueError:
                    continue
                if r.get("status") != "ok" or not (t0 <= r.get("ts", 0) <= t1):
                    continue
                ciclos[minuto(r["ts"])] = r
    except FileNotFoundError:
        err(f"aviso: no existe {HISTORY_FILE}")
    return ciclos


def num(v, d=1):
    return "" if v is None else round(v, d)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde")
    ap.add_argument("--hasta")
    a = ap.parse_args()
    ahora = dt.datetime.now(CR)
    p = lambda s: dt.datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=CR)
    desde = p(a.desde) if a.desde else ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    hasta = p(a.hasta) if a.hasta else ahora
    t0, t1 = int(desde.timestamp()), int(hasta.timestamp())

    z = Zabbix()
    zab = leer_zabbix(z, t0, t1)
    bucle = leer_bucle(t0, t1)

    # El p95 y A llegan una vez por ciclo de sonda: se arrastra el último valor
    ultimo = {}
    filas = []
    for m in range(minuto(t0), minuto(t1) + 60, 60):
        ultimo.update(zab.get(m, {}))
        c = bucle.get(m)
        if c is None:
            continue
        f = dict(ultimo)
        tb, tw = c.get("t_base"), c.get("t_warn")
        f.update({
            "hora": dt.datetime.fromtimestamp(m, CR).strftime("%Y-%m-%d %H:%M"),
            "rho": c.get("rho"), "ventana": c.get("gate"), "k_gps": c.get("factor_gps"),
            "theta_base": tb, "theta_warn": tw,
            "margen": None if tb is None or tw is None else tw - tb,
            "recortado": 1 if c.get("clamped") else 0,
            "A_bucle": c.get("n_t"),
        })
        p95 = f.get("p95_ms")
        f["p95_menos_base"] = None if p95 is None or tb is None else p95 - tb
        f["exceso"] = None if p95 is None or tw is None else p95 - tw
        filas.append(f)

    cols = ["hora", "p95_ms", "p50_ciclo_ms", "A_inst", "A_p95_1h", "n", "rho", "ventana", "k_gps",
            "theta_base", "margen", "theta_warn", "recortado", "p95_menos_base", "exceso"]
    w = csv.writer(sys.stdout)
    w.writerow(cols)
    for f in filas:
        w.writerow([f.get(c) if c in ("hora", "ventana", "recortado") else num(f.get(c), 2) for c in cols])

    # ---------------------------------------------------------------- resumen
    err(f"\nPeriodo {desde:%Y-%m-%d %H:%M} a {hasta:%H:%M} · {len(filas)} minutos con ciclo de MACDT")
    sobre = [f for f in filas if (f.get("exceso") or 0) > 0]
    err(f"Minutos con p95 sobre θ_warn: {len(sobre)}")
    if not filas:
        return

    # Episodios: minutos seguidos sobre el umbral
    episodios, act = [], []
    for f in filas:
        if (f.get("exceso") or 0) > 0:
            act.append(f)
        elif act:
            episodios.append(act); act = []
    if act:
        episodios.append(act)

    idx = {f["hora"]: i for i, f in enumerate(filas)}
    for e in episodios:
        ini, fin = e[0], e[-1]
        i = idx[ini["hora"]]
        antes = filas[max(0, i - 30)]          # 30 min antes de cruzar
        d = lambda c: (ini.get(c) or 0) - (antes.get(c) or 0)
        err(f"\n  {ini['hora'][11:]}–{fin['hora'][11:]} ({len(e)} min), exceso máx {max(x['exceso'] for x in e):.1f} ms")
        err(f"    al cruzar: p95 {num(ini.get('p95_ms'))} · θ_warn {num(ini.get('theta_warn'))} = "
            f"θ_base {num(ini.get('theta_base'))} + margen {num(ini.get('margen'))} · "
            f"A {num(ini.get('A_p95_1h'))} · n {num(ini.get('n'),0)} · ρ {ini.get('rho')}"
            f"{' · RECORTADO' if ini.get('recortado') else ''}")
        err(f"    cambio en los 30 min previos: p95 {d('p95_ms'):+.1f} · θ_base {d('theta_base'):+.1f} "
            f"(A {d('A_p95_1h'):+.1f}) · margen {d('margen'):+.1f} (ρ {d('rho'):+.2f})")
        causas = []
        if d("p95_ms") > 5:
            causas.append("subió la latencia")
        if d("theta_base") < -5:
            causas.append("bajó θ_base porque bajó A(t)")
        if d("margen") < -3:
            causas.append("bajó el margen porque bajó ρ (salieron buses)")
        if ini.get("recortado"):
            causas.append("el umbral estaba en el techo")
        err(f"    lectura: {', '.join(causas) or 'sin un cambio grande en 30 min: la latencia ya estaba sobre lo normal'}")

    # ¿Qué mueve el umbral? Variación minuto a minuto, separada por causa
    dbase, dmarg = [], []
    for x, y in zip(filas, filas[1:]):
        if None not in (x.get("theta_base"), y.get("theta_base"), x.get("margen"), y.get("margen")):
            dbase.append(abs(y["theta_base"] - x["theta_base"]))
            dmarg.append(abs(y["margen"] - x["margen"]))
    if dbase:
        err(f"\nMovimiento total del umbral en el periodo: {sum(dbase):.0f} ms por θ_base (A) · "
            f"{sum(dmarg):.0f} ms por el margen (ρ y k_gps)")

    # ¿La latencia que queda sobre lo normal depende de los buses?
    par = [(f["p95_menos_base"], f["rho"]) for f in filas
           if f.get("p95_menos_base") is not None and f.get("rho") is not None and (f.get("A_p95_1h") or 0) > 0]
    if len(par) > 10 and len({r for _, r in par}) > 1:
        try:
            cor = statistics.correlation([g for g, _ in par], [r for _, r in par])
            err(f"Correlación (p95 − θ_base) con ρ, minutos con horario por delante: {cor:+.2f}  "
                f"(cerca de 0: los buses no explican la latencia que sobra)")
        except statistics.StatisticsError:
            pass
    par2 = [(f["p95_ms"], f["A_p95_1h"]) for f in filas if f.get("p95_ms") is not None and f.get("A_p95_1h") is not None]
    if len(par2) > 10:
        try:
            err(f"Correlación p95 con A(t): {statistics.correlation([p for p, _ in par2], [x for _, x in par2]):+.2f}")
        except statistics.StatisticsError:
            pass


if __name__ == "__main__":
    main()

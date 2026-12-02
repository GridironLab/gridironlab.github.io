"""
=====================================================================
 GRIDIRON LAB — PRUEBA DE FUENTES DE INACTIVOS OFICIALES (falla F-02)
=====================================================================
SOLO PRUEBA. No construye el archivo inactivos/<fecha>.json ni toca la app.
Lo corre la Action .github/workflows/inactivos_prueba.yml en la rama
inspector/inactivos-dia-partido cuando cambia inactivos/prueba/disparo.json.

Qué hace: para cada partido de las fechas pedidas, pregunta a varias fuentes
públicas (sin clave) quién está inactivo y escribe un reporte con:
  - si la fuente respondió (código HTTP o error exacto),
  - qué lista de inactivos sacó y en qué formato (ejemplo real, recortado),
  - si encontró a los inactivos YA CONOCIDOS (validación con respuesta sabida).
Con "hasta_utc" repite cada "cada_min" minutos y anota la PRIMERA hora en que
cada fuente mostró la lista (sirve para saber si sale antes del kickoff).

Ninguna fuente se da por buena de antemano: el reporte dice lo que vio.
Solo usa la biblioteca estándar de Python.
"""

import os
import re
import sys
import json
import time
import html
import datetime
import urllib.request
import urllib.error

AQUI = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

# Abreviaturas de ESPN -> las de nuestros datos (los Rams son LA; Washington es WAS)
ESPN_A_GL = {"LAR": "LA", "WSH": "WAS"}
# Sitio oficial de cada equipo (para buscar su nota de "inactives")
SITIO = {
    "ARI": "azcardinals.com", "ATL": "atlantafalcons.com", "BAL": "baltimoreravens.com", "BUF": "buffalobills.com",
    "CAR": "panthers.com", "CHI": "chicagobears.com", "CIN": "bengals.com", "CLE": "clevelandbrowns.com",
    "DAL": "dallascowboys.com", "DEN": "denverbroncos.com", "DET": "detroitlions.com", "GB": "packers.com",
    "HOU": "houstontexans.com", "IND": "colts.com", "JAX": "jaguars.com", "KC": "chiefs.com",
    "LV": "raiders.com", "LAC": "chargers.com", "LA": "therams.com", "MIA": "miamidolphins.com",
    "MIN": "vikings.com", "NE": "patriots.com", "NO": "neworleanssaints.com", "NYG": "giants.com",
    "NYJ": "newyorkjets.com", "PHI": "philadelphiaeagles.com", "PIT": "steelers.com", "SF": "49ers.com",
    "SEA": "seahawks.com", "TB": "buccaneers.com", "TEN": "tennesseetitans.com", "WAS": "commanders.com",
}
# Nombre corto del equipo para la página del partido en NFL.com (chiefs-at-rams-2026-reg-13)
APODO = {
    "ARI": "cardinals", "ATL": "falcons", "BAL": "ravens", "BUF": "bills", "CAR": "panthers", "CHI": "bears",
    "CIN": "bengals", "CLE": "browns", "DAL": "cowboys", "DEN": "broncos", "DET": "lions", "GB": "packers",
    "HOU": "texans", "IND": "colts", "JAX": "jaguars", "KC": "chiefs", "LV": "raiders", "LAC": "chargers",
    "LA": "rams", "MIA": "dolphins", "MIN": "vikings", "NE": "patriots", "NO": "saints", "NYG": "giants",
    "NYJ": "jets", "PHI": "eagles", "PIT": "steelers", "SF": "49ers", "SEA": "seahawks", "TB": "buccaneers",
    "TEN": "titans", "WAS": "commanders",
}


def ahora():
    return datetime.datetime.now(datetime.timezone.utc)


def pedir(url, como_json=False, timeout=25):
    """GET. Devuelve (codigo, cuerpo_o_json, error). Nunca lanza excepción."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            cuerpo = r.read().decode("utf-8", "replace")
            if como_json:
                return r.status, json.loads(cuerpo), None
            return r.status, cuerpo, None
    except urllib.error.HTTPError as e:
        return e.code, None, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001 — en una prueba queremos el error exacto, no que se caiga
        return None, None, f"{type(e).__name__}: {e}"


def texto_plano(h):
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    return re.sub(r"\s+", " ", html.unescape(h)).strip()


def recortar(x, n=600):
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + " …"


def buscar_claves(obj, patron, ruta="", hallados=None, limite=25):
    """Rutas dentro de un JSON cuya clave o texto contiene el patrón (p. ej. 'inactive')."""
    if hallados is None:
        hallados = []
    if len(hallados) >= limite:
        return hallados
    if isinstance(obj, dict):
        for k, v in obj.items():
            r = f"{ruta}.{k}"
            if re.search(patron, str(k), re.I):
                hallados.append((r, recortar(v, 300)))
            buscar_claves(v, patron, r, hallados, limite)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:200]):
            buscar_claves(v, patron, f"{ruta}[{i}]", hallados, limite)
    elif isinstance(obj, str) and re.search(patron, obj, re.I):
        hallados.append((ruta, recortar(obj, 300)))
    return hallados


# ---------------------------------------------------------------------------
# Partidos de cada fecha (ESPN scoreboard: público, sin clave)
# ---------------------------------------------------------------------------
def partidos_de(fecha):
    url = f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates={fecha}"
    cod, j, err = pedir(url, como_json=True)
    if err:
        return [], f"scoreboard {fecha}: {err}"
    out = []
    for ev in j.get("events", []):
        comp = ev["competitions"][0]
        eq = {}
        for c in comp["competitors"]:
            ab = c["team"]["abbreviation"]
            eq[c["homeAway"]] = {"espn": ab, "gl": ESPN_A_GL.get(ab, ab), "id": c["team"]["id"]}
        out.append({
            "evento": ev["id"], "kickoff_utc": ev.get("date"), "semana": (ev.get("week") or {}).get("number"),
            "temporada": (ev.get("season") or {}).get("year"), "local": eq["home"], "visita": eq["away"],
            "estado": ((comp.get("status") or {}).get("type") or {}).get("name"),
        })
    return out, None


# ---------------------------------------------------------------------------
# Fuentes. Cada una devuelve {"ok", "detalle", "inactivos": {EQUIPO: [nombres]}, "ejemplo"}
# ---------------------------------------------------------------------------
def f_espn_summary(p):
    """API pública de ESPN, resumen del partido: ¿trae algo que diga 'inactive'?"""
    url = f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={p['evento']}"
    cod, j, err = pedir(url, como_json=True)
    if err:
        return {"ok": False, "detalle": err, "inactivos": {}, "ejemplo": url}
    claves = sorted(j.keys())
    hall = buscar_claves(j, r"inactive")
    # 'injuries' del resumen: estatus del reporte de lesiones (NO es la lista de inactivos; se anota aparte)
    lesion = {}
    for t in j.get("injuries", []) or []:
        ab = ESPN_A_GL.get((t.get("team") or {}).get("abbreviation", ""), (t.get("team") or {}).get("abbreviation", ""))
        for x in t.get("injuries", []) or []:
            lesion.setdefault(ab, []).append(f"{(x.get('athlete') or {}).get('displayName')} [{x.get('status')}]")
    inact = {}
    for ruta, val in hall:
        m = re.findall(r'"displayName":\s*"([^"]+)"', val)
        if m:
            inact.setdefault("?", []).extend(m)
    return {"ok": True, "detalle": f"HTTP {cod}; claves: {', '.join(claves)}; rutas con 'inactive': {len(hall)}",
            "inactivos": inact, "ejemplo": {"rutas_inactive": hall[:6], "reporte_lesiones": lesion}}


def f_espn_core_roster(p):
    """API 'core' de ESPN: roster del partido por equipo. Prueba 1 mostró que 'active' es False para
    todos y que 'didNotPlay' es True para 5-7 por equipo: se toma didNotPlay == True y se resuelve el
    nombre completo con la liga 'athlete.$ref'."""
    inact, detalles, ejemplo = {}, [], {}
    for lado in ("visita", "local"):
        t = p[lado]
        url = (f"https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{p['evento']}"
               f"/competitions/{p['evento']}/competitors/{t['id']}/roster?limit=200")
        cod, j, err = pedir(url, como_json=True)
        if err:
            detalles.append(f"{t['gl']}: {err}")
            continue
        entradas = j.get("entries") or []
        if not entradas:
            detalles.append(f"{t['gl']}: HTTP {cod}, sin 'entries' (claves: {', '.join(sorted(j.keys()))})")
            continue
        dnp = [e for e in entradas if e.get("didNotPlay") is True]
        nombres = []
        for e in dnp:
            ref = ((e.get("athlete") or {}).get("$ref") or "").replace("http://", "https://")
            nom = e.get("displayName")
            if ref:
                c2, a, e2 = pedir(ref, como_json=True)
                if not e2:
                    nom = a.get("displayName", nom)
            nombres.append(nom)
        if nombres:
            inact[t["gl"]] = nombres
            ejemplo[t["gl"]] = recortar(dnp[0], 400)
        detalles.append(f"{t['gl']}: HTTP {cod}, {len(entradas)} entradas, didNotPlay=True: {len(dnp)}")
    ok = any("entradas" in d for d in detalles)
    return {"ok": ok, "detalle": " | ".join(detalles), "inactivos": inact, "ejemplo": ejemplo}


def f_espn_cdn(p):
    """JSON de la página del partido de ESPN (cdn.espn.com ... xhr=1): ¿dice 'inactive'?"""
    url = f"https://cdn.espn.com/core/nfl/game?xhr=1&gameId={p['evento']}"
    cod, j, err = pedir(url, como_json=True)
    if err:
        return {"ok": False, "detalle": err, "inactivos": {}, "ejemplo": url}
    hall = buscar_claves(j, r"inactive")
    return {"ok": True, "detalle": f"HTTP {cod}; rutas con 'inactive': {len(hall)}", "inactivos": {},
            "ejemplo": hall[:6]}


def f_nfl_partido(p):
    """Página del partido en NFL.com (HTML): ¿trae la sección de inactivos en el HTML?"""
    sem = p["semana"]
    slug = f"{APODO[p['visita']['gl']]}-at-{APODO[p['local']['gl']]}-{p['temporada']}-reg-{sem}"
    url = f"https://www.nfl.com/games/{slug}"
    cod, h, err = pedir(url)
    if err:
        return {"ok": False, "detalle": f"{url}: {err}", "inactivos": {}, "ejemplo": ""}
    t = texto_plano(h)
    pos = [m.start() for m in re.finditer(r"inactive", t, re.I)]
    trozos = [t[max(0, i - 150): i + 400] for i in pos[:3]]
    return {"ok": True, "detalle": f"{url}: HTTP {cod}, {len(h)} bytes, 'inactive' aparece {len(pos)} veces",
            "inactivos": {}, "ejemplo": trozos}


def f_sitio_equipo(p):
    """Sitio oficial de cada equipo: nota de 'inactives' DE ESTA SEMANA en /news/ (la liga debe decir
    week-<N>; una nota de otra semana no cuenta) y el texto de la nota desde su fecha de publicación."""
    inact, det, ej = {}, [], {}
    sem = str(p["semana"])
    for lado in ("visita", "local"):
        eq = p[lado]["gl"]
        base = f"https://www.{SITIO[eq]}"
        cod, h, err = pedir(base + "/news/")
        if err:
            det.append(f"{eq}: /news/ {err}")
            continue
        links = []
        for href in re.findall(r'href="([^"]+)"', h):
            if re.search(r"inactive", href, re.I) and href not in links:
                links.append(href)
        buenas = [l for l in links if re.search(rf"week-?{sem}(?!\d)", l, re.I)]
        if not buenas:
            det.append(f"{eq}: /news/ HTTP {cod}; ligas con 'inactive': {len(links)}, de la semana {sem}: 0"
                       + (f" (la más reciente: {links[0]})" if links else ""))
            continue
        url = buenas[0] if buenas[0].startswith("http") else base + buenas[0]
        cod2, h2, err2 = pedir(url)
        if err2:
            det.append(f"{eq}: {url} {err2}")
            continue
        t = texto_plano(h2)
        m = re.search(r"[A-Z][a-z]{2} \d{1,2}, \d{4} at \d{1,2}:\d{2} [AP]M", t)
        fecha = m.group(0) if m else "(sin fecha visible)"
        cuerpo = t[m.end(): m.end() + 1500] if m else t[:1500]
        ej[eq] = {"url": url, "publicada (hora del Este)": fecha, "texto": cuerpo}
        inact[eq] = [t]          # texto completo de la nota, solo para validar nombres conocidos
        det.append(f"{eq}: nota {url} (HTTP {cod2}, publicada {fecha})")
    return {"ok": bool(ej), "detalle": " | ".join(det), "inactivos": inact, "ejemplo": ej}


_NFLVERSE = {}


def f_nflverse(p):
    """Roster semanal de nflverse (CSV en GitHub): jugadores con status INA en esa semana."""
    if "csv" not in _NFLVERSE:
        rel = pedir("https://api.github.com/repos/nflverse/nflverse-data/releases/tags/weekly_rosters", como_json=True)
        act = None
        if not rel[2]:
            for a in rel[1].get("assets", []):
                if a.get("name") == f"roster_weekly_{p['temporada']}.csv":
                    act = a.get("updated_at")
        cod, txt, err = pedir("https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/"
                              f"roster_weekly_{p['temporada']}.csv", timeout=90)
        _NFLVERSE["csv"] = (cod, txt, err, act)
    cod, txt, err, act = _NFLVERSE["csv"]
    if err:
        return {"ok": False, "detalle": err, "inactivos": {}, "ejemplo": ""}
    filas = txt.splitlines()
    cab = filas[0].split(",")
    try:
        iw, it, ist, inom = cab.index("week"), cab.index("team"), cab.index("status"), cab.index("full_name")
    except ValueError:
        return {"ok": False, "detalle": f"columnas inesperadas: {cab[:20]}", "inactivos": {}, "ejemplo": ""}
    import csv
    inact, semanas = {}, set()
    for r in csv.reader(filas[1:]):
        if len(r) <= max(iw, it, ist, inom):
            continue
        semanas.add(r[iw])
        if r[iw] == str(p["semana"]) and r[it] in (p["local"]["gl"], p["visita"]["gl"]) and r[ist] == "INA":
            inact.setdefault(r[it], []).append(r[inom])
    ult = max((int(s) for s in semanas if s.isdigit()), default=None)
    return {"ok": True, "detalle": f"archivo actualizado {act}; última semana en el archivo: {ult}",
            "inactivos": inact, "ejemplo": cab[:12]}


FUENTES = [
    ("ESPN API resumen (site.api)", f_espn_summary),
    ("ESPN API core roster (sports.core.api)", f_espn_core_roster),
    ("ESPN página del partido (cdn.espn.com xhr)", f_espn_cdn),
    ("NFL.com página del partido", f_nfl_partido),
    ("Sitio oficial de cada equipo (/news/)", f_sitio_equipo),
    ("nflverse roster semanal (status INA)", f_nflverse),
]


def contiene(inact, nombre):
    todo = " ".join(" ".join(v) for v in inact.values()).lower()
    return nombre.lower() in todo


def una_ronda(partidos, conocidos):
    filas = []
    for p in partidos:
        for nom, f in FUENTES:
            try:
                r = f(p)
            except Exception as e:  # noqa: BLE001
                r = {"ok": False, "detalle": f"falló el código de la prueba: {type(e).__name__}: {e}",
                     "inactivos": {}, "ejemplo": ""}
            val = {}
            for eq in (p["local"]["gl"], p["visita"]["gl"]):
                for n in conocidos.get(eq, []):
                    val[n] = contiene(r["inactivos"], n)
            filas.append({"partido": f"{p['visita']['gl']} @ {p['local']['gl']}", "fuente": nom,
                          "hora_utc": ahora().isoformat(timespec="seconds"), **r, "validacion": val})
    return filas


def escribir(cfg, partidos, rondas, primeras, errores):
    sello = ahora().strftime("%Y%m%d_%H%M")
    carpeta = os.path.join(AQUI, "reportes")
    os.makedirs(carpeta, exist_ok=True)
    base = os.path.join(carpeta, f"reporte_{sello}")
    with open(base + ".json", "w", encoding="utf-8") as fh:
        json.dump({"config": cfg, "partidos": partidos, "errores": errores, "primera_vez_con_lista": primeras,
                   "rondas": rondas}, fh, ensure_ascii=False, indent=1)
    L = [f"# Prueba de fuentes de inactivos — {sello} UTC", "",
         f"Configuración: `{json.dumps(cfg, ensure_ascii=False)}`", ""]
    if errores:
        L += ["## Errores al leer partidos", *[f"- {e}" for e in errores], ""]
    L += ["## Partidos", *[f"- {p['visita']['gl']} @ {p['local']['gl']} · evento ESPN {p['evento']} · "
                           f"kickoff {p['kickoff_utc']} · semana {p['semana']} · estado {p['estado']}" for p in partidos], ""]
    if primeras:
        L += ["## Primera hora (UTC) en que cada fuente mostró inactivos", "",
              *[f"- {k}: {v}" for k, v in sorted(primeras.items())], ""]
    L += [f"## Última ronda ({len(rondas)} rondas en total)", ""]
    for r in rondas[-1] if rondas else []:
        L += [f"### {r['partido']} — {r['fuente']}",
              f"- Respondió: **{'sí' if r['ok'] else 'no'}** · {r['detalle']}",
              f"- Inactivos que sacó: {('(texto de la nota: ver ejemplo)' if 'Sitio' in r['fuente'] else recortar(r['inactivos'], 900)) if r['inactivos'] else '(ninguno)'}",
              f"- Validación con inactivos conocidos: {r['validacion'] or '(sin conocidos para este partido)'}",
              f"- Ejemplo del formato: `{recortar(r['ejemplo'], 2200)}`", ""]
    with open(base + ".md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))
    print("\n".join(L))
    return base


def main():
    cfg = json.load(open(os.path.join(AQUI, "disparo.json"), encoding="utf-8"))
    conocidos = cfg.get("inactivos_conocidos", {})
    hasta = cfg.get("hasta_utc")
    hasta = datetime.datetime.fromisoformat(hasta.replace("Z", "+00:00")) if hasta else None
    cada = 60 * int(cfg.get("cada_min", 10))
    partidos, errores = [], []
    for f in cfg["fechas"]:
        ps, e = partidos_de(f)
        partidos += [p for p in ps if not cfg.get("equipos") or
                     p["local"]["gl"] in cfg["equipos"] or p["visita"]["gl"] in cfg["equipos"]]
        if e:
            errores.append(e)
    print(f"{len(partidos)} partidos; errores: {errores}")
    rondas, primeras = [], {}
    while True:
        filas = una_ronda(partidos, conocidos)
        rondas.append(filas)
        for r in filas:
            k = f"{r['partido']} · {r['fuente']}"
            if r["inactivos"] and k not in primeras:
                primeras[k] = r["hora_utc"]
        print(f"ronda {len(rondas)} {ahora().isoformat(timespec='seconds')}: "
              f"{sum(1 for r in filas if r['inactivos'])} de {len(filas)} con inactivos")
        if not hasta or ahora() + datetime.timedelta(seconds=cada) > hasta:
            break
        time.sleep(cada)
    # En modo sondeo solo se guardan la primera y la última ronda completas (más las horas de aparición)
    guardar = rondas if len(rondas) <= 2 else [rondas[0], rondas[-1]]
    escribir(cfg, partidos, guardar, primeras, errores)


if __name__ == "__main__":
    sys.exit(main())

"""
=====================================================================
 GRIDIRON LAB — RELOJ DE FOTOS DE MOMIOS (cierre y diaria)
=====================================================================
Por qué existe: desde el 9 dic 2026 GitHub se salta casi todas las corridas
programadas (cron) de "Fotos de momios" en el repo privado gridironlab-datos:
pasó de ~15 corridas al día a 2 o 3, y la semana 14 se quedó sin fotos de
cierre. Una foto de cierre que no se toma ya no se recupera.

Cómo lo arregla: este script NO toma fotos ni ve momios. Solo es un reloj:
  1. Lee la lista de partidos (gratis en The Odds API; si falla, nflverse).
  2. Calcula a qué horas hace falta una foto:
       - cierre: 20 min y 7 min antes de cada kickoff (la de 7 es respaldo;
         si la de 20 salió bien, crudo.py no repite y no gasta créditos);
       - diaria: 12:25 CDMX, si hay partido en las 36 h siguientes.
  3. Duerme hasta cada hora y "aprieta el botón" Run workflow de fotos.yml en
     el repo privado (workflow_dispatch). Las corridas a mano no se las salta
     GitHub: arrancan en segundos.
  4. Una corrida de GitHub dura máximo 6 h. Si queda trabajo más lejos, se
     vuelve a lanzar a sí mismo antes de terminar (una cadena de eslabones).

Vive en este repo PÚBLICO porque aquí los minutos de Actions son gratis; dormir
en el repo privado gastaría su cuota. Por eso no imprime ni toca momios: la
decisión de qué foto tomar (y el candado de nunca guardar momios de después del
kickoff) sigue siendo de crudo.py en el repo privado.

Necesita:
  ODDS_API_KEY          (ya existe aquí) para la lista de partidos, que es gratis.
  DATOS_DISPATCH_TOKEN  token de grano fino SOLO para gridironlab-datos con
                        permiso "Actions: Read and write". Nunca se imprime.
  GITHUB_TOKEN          lo pone GitHub; sirve para relanzar este mismo reloj.

Prueba sin dormir ni lanzar nada (imprime el plan):
  RELOJ_ENSAYO=1 python3 momios/reloj.py
"""

import os
import sys
import csv
import io
import json
import time
import datetime as dt
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

UTC, ET, CDMX = dt.timezone.utc, ZoneInfo("America/New_York"), ZoneInfo("America/Mexico_City")
ODDS = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl/events"
GAMES = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
REPO_DATOS = os.environ.get("REPO_DATOS", "GridironLab/gridironlab-datos")
FLUJO_DATOS = "fotos.yml"
REPO_AQUI = os.environ.get("GITHUB_REPOSITORY", "GridironLab/gridironlab.github.io")
FLUJO_AQUI = "reloj.yml"
RAMA = os.environ.get("GITHUB_REF_NAME", "main")

CIERRE_MIN = (20, 7)        # minutos antes del kickoff en que se lanza fotos.yml (ventana de crudo.py: 60 a 2)
HORA_DIARIA = (12, 25)      # CDMX; crudo.py toma la "diaria" desde las 12:20 (cuando GL ya publicó)
DIARIA_H = 36               # crudo.py solo toma la diaria si el kickoff es en 36 h o menos
HORIZONTE_H = 30            # solo se encadena si hay algo que hacer en las próximas 30 h
                            # (30 y no 24: el sábado la tarea diaria sube ~11:52 CDMX y el domingo
                            #  temprano se juega a las 11:00 CDMX, ~23 h 08 después)
ESLABON_MIN = 330           # cada corrida duerme como máximo 5 h 30 (GitHub corta a las 6 h; el yml pone 350)
ENSAYO = os.environ.get("RELOJ_ENSAYO") == "1"


def ahora():
    falso = os.environ.get("RELOJ_AHORA")             # solo para probar: "2026-12-17T18:30:00Z"
    if falso:
        return dt.datetime.fromisoformat(falso.replace("Z", "+00:00"))
    return dt.datetime.now(UTC)


def hhmm(t):
    return f"{t:%a %d %H:%M} UTC ({t.astimezone(CDMX):%H:%M} CDMX)"


# ---------------------------------------------------------------------
# 1) Kickoffs
# ---------------------------------------------------------------------
def kickoffs_odds():
    """Lista gratis de The Odds API (no gasta créditos). La clave va en la URL: nunca se imprime la URL."""
    clave = os.environ.get("ODDS_API_KEY")
    if not clave:
        raise RuntimeError("sin ODDS_API_KEY")
    url = f"{ODDS}?{urllib.parse.urlencode({'apiKey': clave})}"
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            datos = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"The Odds API respondió {e.code}") from None
    except Exception as e:                           # noqa: BLE001 — el mensaje no lleva la URL
        raise RuntimeError(f"The Odds API no respondió ({type(e).__name__})") from None
    return sorted({dt.datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00")) for ev in datos})


def kickoffs_nflverse():
    """Respaldo: calendario de nflverse (hora del Este)."""
    with urllib.request.urlopen(GAMES, timeout=60) as r:
        texto = r.read().decode("utf-8")
    kos = set()
    for g in csv.DictReader(io.StringIO(texto)):
        if g.get("home_score"):                      # ya se jugó
            continue
        try:
            d = dt.datetime.strptime(f"{g['gameday']} {g['gametime']}", "%Y-%m-%d %H:%M").replace(tzinfo=ET)
        except (KeyError, ValueError):
            continue
        kos.add(d.astimezone(UTC))
    return sorted(kos)


def kickoffs():
    try:
        kos = kickoffs_odds()
        print(f"Lista de partidos: The Odds API ({len(kos)} kickoffs)")
        return kos
    except RuntimeError as e:
        print(f"::warning::{e}; uso el calendario de nflverse")
    kos = kickoffs_nflverse()
    print(f"Lista de partidos: nflverse ({len(kos)} kickoffs)")
    return kos


# ---------------------------------------------------------------------
# 2) Plan: a qué horas lanzar fotos.yml
# ---------------------------------------------------------------------
def plan(t0, kos):
    """Devuelve [(hora, motivo)] ordenado, solo dentro del horizonte. Puro: se puede probar con cualquier t0."""
    fin = t0 + dt.timedelta(hours=HORIZONTE_H)
    tareas = []
    for ko in kos:
        if ko <= t0 + dt.timedelta(minutes=2):       # ya empezó o ya no da tiempo (crudo.py exige ≥2 min)
            continue
        quien = f"cierre del kickoff {ko:%H:%M} UTC"
        for m in CIERRE_MIN:
            t = ko - dt.timedelta(minutes=m)
            if t <= fin:
                tareas.append((max(t, t0), quien))   # si ya pasó la hora pero sigue en ventana: ahora mismo
        # si el reloj arranca dentro de la ventana de cierre (60 a 20 min), dispara ya
        if ko - dt.timedelta(minutes=60) <= t0 < ko - dt.timedelta(minutes=CIERRE_MIN[0]):
            tareas.append((t0, quien + " (arranqué dentro de la ventana)"))
    # diaria: las 12:25 CDMX de hoy, solo si caen en este eslabón (o pasaron hace menos de 3 h: crudo.py decide si
    # ya está tomada). No alarga la cadena: la diaria de mañana la arranca la subida de la tarea diaria de mañana.
    local = t0.astimezone(CDMX)
    hoy = local.replace(hour=HORA_DIARIA[0], minute=HORA_DIARIA[1], second=0, microsecond=0)
    for d in (hoy, hoy + dt.timedelta(days=1)):
        du = d.astimezone(UTC)
        if du < t0 - dt.timedelta(hours=3) or du > t0 + dt.timedelta(minutes=ESLABON_MIN):
            continue
        if any(du < ko <= du + dt.timedelta(hours=DIARIA_H) for ko in kos):
            tareas.append((max(du, t0), f"diaria {d:%d %b}"))
    # juntar las que caen a menos de 3 min (una sola corrida de fotos.yml sirve para todos los partidos)
    tareas.sort()
    juntas = []
    for t, q in tareas:
        if juntas and (t - juntas[-1][0]) < dt.timedelta(minutes=3):
            juntas[-1] = (juntas[-1][0], juntas[-1][1] + " + " + q)
        else:
            juntas.append((t, q))
    return juntas


# ---------------------------------------------------------------------
# 3) Lanzar workflows
# ---------------------------------------------------------------------
def lanzar(repo, flujo, token, rama="main"):
    """workflow_dispatch. Devuelve True si GitHub lo aceptó (204). Tres intentos."""
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{flujo}/dispatches"
    cuerpo = json.dumps({"ref": rama}).encode()
    for intento in range(3):
        req = urllib.request.Request(url, data=cuerpo, method="POST", headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "gridironlab-reloj"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status == 204:
                    return True
        except urllib.error.HTTPError as e:
            print(f"  ! {repo}/{flujo}: GitHub respondió {e.code}")
            if e.code in (401, 403, 404, 422):       # token o permisos: reintentar no sirve
                return False
        except Exception as e:                       # noqa: BLE001
            print(f"  ! {repo}/{flujo}: {type(e).__name__}")
        time.sleep(15 * (intento + 1))
    return False


def main():
    t0 = ahora()
    print(f"Reloj de fotos · arranqué {hhmm(t0)} · eslabón de hasta {ESLABON_MIN} min · horizonte {HORIZONTE_H} h")
    token_datos = os.environ.get("DATOS_DISPATCH_TOKEN", "")
    if not token_datos and not ENSAYO:
        print("::error::Falta el secreto DATOS_DISPATCH_TOKEN: el reloj no puede lanzar las fotos del repo privado.")
        return 1
    tareas = plan(t0, kickoffs())
    limite = t0 + dt.timedelta(minutes=ESLABON_MIN)
    mias = [x for x in tareas if x[0] <= limite]
    resto = [x for x in tareas if x[0] > limite]
    print(f"Plan: {len(tareas)} lanzamientos en {HORIZONTE_H} h · {len(mias)} en este eslabón")
    for t, q in tareas:
        print(f"  {'·' if t <= limite else '→'} {hhmm(t)}  {q}")
    if ENSAYO:
        print("Ensayo: no duermo ni lanzo nada.")
        return 0

    fallas = 0
    for t, q in mias:
        espera = (t - ahora()).total_seconds()
        if espera > 0:
            time.sleep(espera)
        ok = lanzar(REPO_DATOS, FLUJO_DATOS, token_datos)
        print(f"{hhmm(ahora())} · fotos.yml {'lanzado' if ok else 'NO SE PUDO LANZAR'} · {q}")
        if not ok:
            fallas += 1
            print(f"::error::No se pudo lanzar fotos.yml ({q}). Revisa el secreto DATOS_DISPATCH_TOKEN.")

    if resto:
        # Hay cierres más allá de este eslabón: dormir hasta el límite y lanzar el siguiente eslabón (si se lanzara
        # antes, el nuevo tampoco alcanzaría su primera foto y la cadena giraría en vacío).
        # GitHub sí permite que GITHUB_TOKEN lance un workflow_dispatch (es la excepción a su regla).
        espera = (limite - ahora()).total_seconds()
        if espera > 0:
            print(f"Duermo hasta {hhmm(limite)} y paso la estafeta al siguiente eslabón")
            time.sleep(espera)
        ok = lanzar(REPO_AQUI, FLUJO_AQUI, os.environ.get("GITHUB_TOKEN", ""), RAMA)
        print(f"Siguiente eslabón: {'lanzado' if ok else 'NO SE PUDO LANZAR'} (próximo: {hhmm(resto[0][0])})")
        if not ok:
            fallas += 1
            print("::error::No se pudo relanzar el reloj; lo volverá a arrancar la próxima subida a main o el horario.")
    else:
        print("No hay más fotos en el horizonte: la cadena termina aquí.")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())

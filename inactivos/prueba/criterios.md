# F-02 — Criterios para elegir la fuente de inactivos (fijados ANTES de la prueba del jueves 3 dic)

Fijados por Patricio el 2 dic 2026, antes de ver el resultado. No se cambian después de verlo.

Medida: minutos entre la PRIMERA ronda del sondeo (cada 5 min) en que la fuente muestra la lista
del partido y el kickoff programado (KC @ LA: 2026-12-04 01:15 UTC = jueves 19:15 CDMX).

1. ESPN (API core, `didNotPlay`) es la fuente PRINCIPAL si la lista aparece **>= 45 min** antes del kickoff
   (margen para correr el pipeline y publicar).
2. Si aparece **15–45 min** antes: ESPN queda solo de respaldo; la principal es la nota oficial del equipo.
3. Si solo aparece al empezar el partido (o < 15 min antes): no sirve para el control; plan = leer la nota
   del equipo buscando solo los nombres proyectados de ese equipo.

- Un solo partido (jueves de noche) es una sola muestra: antes de dar la fuente por buena para todos los
  horarios se mide también el domingo 6 dic (un partido temprano y uno de tarde).
- Cuando exista el control: si la fuente falla dos días de partido seguidos, el AVISO lo dice explícitamente.
- Nada más se construye hasta la decisión de Patricio.

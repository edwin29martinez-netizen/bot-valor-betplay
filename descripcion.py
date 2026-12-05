"""Traduce un mercado de OddsPapi a una frase clara en español.

Devuelve None para los mercados que el bot no sabe explicar con certeza
(por ejemplo los hándicaps, cuyo signo no está documentado): esos no se alertan.
"""
from __future__ import annotations

import math

UNIDADES = {
    "": {"soccer": "goles", "basketball": "puntos", "volleyball": "puntos"},
    "corners": "tiros de esquina (córners)",
    "yellow-cards": "tarjetas amarillas",
    "red-cards": "tarjetas rojas",
    "cards": "tarjetas",
    "bookings": "tarjetas",
}
PARTES = {
    "soccer": {"fulltime": "en el tiempo reglamentario (90 min + reposición)", "result": "incluyendo prórroga",
               "p1": "en el PRIMER TIEMPO", "p2": "en el SEGUNDO TIEMPO"},
    "basketball": {"result": "incluyendo prórroga", "fulltime": "en tiempo reglamentario",
                   "p1": "en el PRIMER CUARTO", "p2": "en el SEGUNDO CUARTO", "p3": "en el TERCER CUARTO", "p4": "en el CUARTO CUARTO"},
    "volleyball": {"result": "en el partido", "fulltime": "en el partido",
                   "p1": "en el PRIMER SET", "p2": "en el SEGUNDO SET", "p3": "en el TERCER SET"},
}


def num(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def _lado(nombre: str) -> str:
    n = nombre.strip().lower().replace(" ", "")
    return {"home": "1", "draw": "x", "away": "2", "over": "over", "under": "under", "yes": "si", "no": "no",
            "sí": "si", "si": "si", "más": "over", "menos": "under", "2x": "x2"}.get(n, n)


def describir(info: dict, oid: str, eq1: str, eq2: str, deporte: str) -> dict | None:
    """info: mercado del catálogo (tipo, periodo, handicap, resultados, nombre)."""
    tipo = (info.get("tipo") or "").lower()
    periodo = (info.get("periodo") or "fulltime").lower()
    parte = PARTES.get(deporte, {}).get(periodo)
    if not parte:
        return None
    lado = _lado(info["resultados"].get(oid, ""))
    h = info.get("handicap") or 0
    try:
        h = float(h)
    except (TypeError, ValueError):
        return None
    equipo = {"1": eq1, "2": eq2}

    # ---- ganador del partido
    if tipo in ("1x2", "moneyline"):
        if lado in ("1", "2"):
            otro = eq2 if lado == "1" else eq1
            perder = f"Si empatan o gana {otro}, pierdes." if tipo == "1x2" else f"Si gana {otro}, pierdes."
            return {"apuesta": f"Gana {equipo[lado]}", "ganas_si": f"{equipo[lado]} gana {parte}. {perder}",
                    "mercado": "Resultado final (1X2)" if tipo == "1x2" else "Ganador del partido"}
        if lado == "x":
            return {"apuesta": "Empate", "ganas_si": f"El partido termina empatado {parte}.",
                    "mercado": "Resultado final (1X2)"}
        return None

    if tipo == "doublechance":
        textos = {"1x": (f"{eq1} gana o empata", f"Solo pierdes si gana {eq2}."),
                  "x2": (f"{eq2} gana o empata", f"Solo pierdes si gana {eq1}."),
                  "12": ("Gana cualquiera de los dos (no hay empate)", "Solo pierdes si empatan.")}
        if lado not in textos:
            return None
        a, b = textos[lado]
        return {"apuesta": a, "ganas_si": f"{a} {parte}. {b}", "mercado": "Doble oportunidad"}

    if tipo == "drawnobet" and lado in ("1", "2"):
        return {"apuesta": f"Gana {equipo[lado]} (empate no cuenta)",
                "ganas_si": f"{equipo[lado]} gana {parte}. Si empatan te DEVUELVEN la plata. "
                            f"Si gana {eq2 if lado == '1' else eq1}, pierdes.",
                "mercado": "Apuesta sin empate"}

    if tipo == "1x2-corners" and lado in ("1", "x", "2"):
        a = {"1": f"{eq1} saca MÁS córners que {eq2}", "2": f"{eq2} saca MÁS córners que {eq1}",
             "x": "Los dos sacan el MISMO número de córners"}[lado]
        return {"apuesta": a, "ganas_si": f"{a} {parte}.", "mercado": "Córners 1X2"}

    if tipo in ("btts", "bothteamstoscore") or "both teams" in info.get("nombre", "").lower():
        if lado == "si":
            return {"apuesta": "Ambos equipos marcan: SÍ",
                    "ganas_si": f"{eq1} y {eq2} hacen al menos un gol cada uno {parte}.",
                    "mercado": "Ambos equipos marcan"}
        if lado == "no":
            return {"apuesta": "Ambos equipos marcan: NO",
                    "ganas_si": f"Al menos uno de los dos equipos NO hace gol {parte}.",
                    "mercado": "Ambos equipos marcan"}
        return None

    # ---- totales (del partido o de un equipo)
    if tipo.startswith("totals") or tipo.startswith("teamtotals"):
        if lado not in ("over", "under") or h <= 0:
            return None
        resto = tipo.replace("teamtotals", "").replace("totals", "").strip("-")
        de_equipo = None
        for sufijo, eq in (("team1", eq1), ("team2", eq2)):
            if resto.endswith(sufijo):
                de_equipo, resto = eq, resto[: -len(sufijo)].strip("-")
        unidad = UNIDADES.get(resto)
        if isinstance(unidad, dict):
            unidad = unidad.get(deporte)
        if not unidad:
            return None
        if h % 1 == 0.5:
            minimo, maximo = math.floor(h) + 1, math.floor(h)
            regla = (f"Hay {minimo} o más" if lado == "over" else f"Hay {maximo} o menos")
        elif h % 1 == 0:
            regla = (f"Hay {int(h) + 1} o más (con exactamente {int(h)} te devuelven la plata)"
                     if lado == "over" else
                     f"Hay {int(h) - 1} o menos (con exactamente {int(h)} te devuelven la plata)")
        else:
            return None  # líneas de cuarto (2,25 / 2,75): reglas confusas, no se alertan
        quien = f" de {de_equipo}" if de_equipo else " en total (sumando los dos equipos)"
        palabra = "MÁS" if lado == "over" else "MENOS"
        return {"apuesta": f"{palabra} de {num(h)} {unidad}{quien}",
                "ganas_si": f"{regla} {unidad}{quien} {parte}.",
                "mercado": f"Total de {unidad.split(' (')[0]}" + (f" – {de_equipo}" if de_equipo else "")}

    return None  # hándicaps y demás: no se alertan hasta confirmar sus reglas


# ---------------------------------------------------------------- chequeo de sentido común
# Promedios típicos por partido completo en fútbol (ligas principales, aprox.)
PROMEDIOS = {"": 2.7, "corners": 9.8, "yellow-cards": 4.2, "cards": 4.4, "bookings": 4.4, "red-cards": 0.2}
FACTOR_PERIODO = {"fulltime": 1.0, "result": 1.0, "p1": 0.45, "p2": 0.55}


def _poisson_hasta(k: int, lam: float) -> float:
    termino, total = math.exp(-lam), 0.0
    for i in range(k + 1):
        if i:
            termino *= lam / i
        total += termino
    return total


def chequeo_promedio(info: dict, oid: str, deporte: str, prob: float, lam_equipos: float | None = None) -> str | None:
    """Compara la probabilidad de Pinnacle con la de un partido 'típico'.
    Devuelve un texto corto, o None si no aplica (no es un total de fútbol)."""
    tipo = (info.get("tipo") or "").lower()
    if deporte != "soccer" or not (tipo.startswith("totals") or tipo.startswith("teamtotals")):
        return None
    lado = _lado(info["resultados"].get(oid, ""))
    try:
        h = float(info.get("handicap") or 0)
    except (TypeError, ValueError):
        return None
    if lado not in ("over", "under") or h % 1 != 0.5:
        return None
    resto = tipo.replace("teamtotals", "").replace("totals", "").strip("-")
    de_equipo = resto.endswith("team1") or resto.endswith("team2")
    resto = resto.replace("team1", "").replace("team2", "").strip("-")
    if resto not in PROMEDIOS:
        return None
    if lam_equipos:
        lam = lam_equipos
        base = f"Con los promedios de temporada de estos dos equipos se esperan ~{num(round(lam, 1))}"
    else:
        lam = PROMEDIOS[resto] * FACTOR_PERIODO.get((info.get("periodo") or "fulltime").lower(), 1.0)
        if de_equipo:
            lam /= 2
        base = f"En un partido típico hay ~{num(round(lam, 1))} en promedio"
    k = math.floor(h)
    tipico = _poisson_hasta(k, lam) if lado == "under" else 1 - _poisson_hasta(k, lam)
    texto = f"{base}, así que esto pasaría ~{tipico:.0%} de las veces; Pinnacle dice {prob:.0%}."
    if abs(tipico - prob) > 0.20:
        return ("⚠️ <b>DATO RARO, REVISA ANTES</b>: " + texto +
                " La diferencia es grande: puede que el mercado de BetPlay tenga otra línea u otras reglas "
                "(ej. contar la roja como 2). Si en BetPlay no ves exactamente esta línea y cuota, NO apuestes.")
    return "✔️ Coherente con los promedios: " + texto


# ---------------------------------------------------------------- contraparte para surebet manual
CALCULADORA = "https://claude.ai/artifact/PVaJXghQUqrqK57Gji74mC"


def contraparte(info: dict, oid: str, eq1: str, eq2: str, deporte: str, cuota_betplay: float) -> dict | None:
    """Qué apostar en OTRA casa para cubrir la apuesta de BetPlay, y la cuota mínima para que sea surebet.
    Solo para mercados de dos lados (o 1X2 contra doble oportunidad)."""
    tipo = (info.get("tipo") or "").lower()
    lado = _lado(info["resultados"].get(oid, ""))
    texto = None
    if tipo == "1x2" and deporte == "soccer":
        per = (info.get("periodo") or "fulltime").lower()
        parte = PARTES["soccer"].get(per, "") if per in ("p1", "p2") else ""
        texto = {"1": (f"{eq2} gana o empata", "Doble oportunidad"),
                 "2": (f"{eq1} gana o empata", "Doble oportunidad"),
                 "x": ("Gana cualquiera de los dos (no empate)", "Doble oportunidad")}.get(lado)
        if texto:
            texto = (texto[0] + (f" ({parte})" if parte else ""), texto[1])
    elif tipo == "doublechance":
        otro = {"1x": "2", "x2": "1", "2x": "1", "12": "x"}.get(lado)
        if otro:
            d = describir({**info, "tipo": "1x2", "resultados": {"o": otro}}, "o", eq1, eq2, deporte)
            texto = (d["apuesta"], d["mercado"]) if d else None
    elif len(info.get("resultados", {})) == 2:
        otro_oid = next((o for o in info["resultados"] if o != oid), None)
        d = describir(info, otro_oid, eq1, eq2, deporte) if otro_oid else None
        texto = (d["apuesta"], d["mercado"]) if d else None
    if not texto or cuota_betplay <= 1:
        return None
    resto = 1 - 1 / cuota_betplay
    if resto <= 0:
        return None
    return {"apuesta": texto[0], "mercado": texto[1],
            "minima": 1 / resto,                       # desde aquí no pierdes
            "buena": 1 / (1 / 1.01 - 1 / cuota_betplay) if 1 / 1.01 > 1 / cuota_betplay else None}  # +1 %

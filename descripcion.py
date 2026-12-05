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

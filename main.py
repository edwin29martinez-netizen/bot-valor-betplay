"""Bot de valor en BetPlay y surebets. Lo ejecuta GitHub Actions varias veces al día."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import requests

import analisis
import config
import descripcion
import oddspapi
import pronosticos

ENVIADAS = Path(__file__).parent / "data" / "enviadas.json"
CO = timezone(timedelta(hours=-5))
EMOJI = {"soccer": "⚽", "basketball": "🏀", "volleyball": "🏐"}
CASAS = {"betplay": "BetPlay", "betsson": "Betsson", "bwin": "bwin", "stake": "Stake"}
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def telegram(texto: str) -> None:
    token, chat = os.getenv("TELEGRAM_TOKEN", "").strip(), os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        print("---- [modo prueba] ----\n" + texto)
        return
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": chat, "text": texto, "parse_mode": "HTML",
                            "disable_web_page_preview": True}, timeout=20)
    if r.status_code != 200:
        print("Telegram:", r.status_code, r.text[:300])
    r.raise_for_status()


def pesos(x: float) -> str:
    return "$" + f"{x:,.0f}".replace(",", ".")


def cuota(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def porcentaje(x: float) -> str:
    return f"{x * 100:.1f} %".replace(".", ",")


def hora_co(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(CO)
        h = d.strftime("%I:%M").lstrip("0")
        return f"{DIAS[d.weekday()]} {d.strftime('%d/%m')} · {h} {'a. m.' if d.hour < 12 else 'p. m.'}"
    except Exception:
        return iso


def equipos(p: dict, cache: dict) -> tuple[str, str]:
    return (cache["participantes"].get(str(p.get("participant1Id")), "Local"),
            cache["participantes"].get(str(p.get("participant2Id")), "Visitante"))


def deporte(p: dict, cache: dict) -> str:
    return cache["deporte_torneo"].get(str(p.get("tournamentId")), "")


def encabezado(p: dict, cache: dict) -> str:
    eq1, eq2 = equipos(p, cache)
    tid = str(p.get("tournamentId"))
    return (f"{EMOJI.get(deporte(p, cache), '🎯')} {escape(cache['nombres_torneos'].get(tid, ''))}\n"
            f"🏟️ <b>{escape(eq1)}</b> (local) vs <b>{escape(eq2)}</b> (visitante)\n"
            f"🗓️ {hora_co(p.get('startTime', ''))}")


def _n(x, dec=1):
    return "—" if x is None else f"{x:.{dec}f}".replace(".", ",")


def texto_estadisticas(pr: dict, eq1: str, eq2: str) -> str:
    l, v = pr["local"], pr["visita"]
    filas = ["📈 <b>Temporada (API-Football)</b>"]
    if l.get("forma") or v.get("forma"):
        filas.append(f"• Forma últimos 5 (G/E/P): {escape(eq1)} {l.get('forma') or '—'} · "
                     f"{escape(eq2)} {v.get('forma') or '—'}")
    if l.get("gf") is not None or v.get("gf") is not None:
        filas.append(f"• Goles por partido (a favor/en contra): {escape(eq1)} de local {_n(l.get('gf'))}/{_n(l.get('gc'))}"
                     f" · {escape(eq2)} de visitante {_n(v.get('gf'))}/{_n(v.get('gc'))}")
    if l.get("amarillas") is not None or v.get("amarillas") is not None:
        filas.append(f"• Amarillas por partido: {escape(eq1)} {_n(l.get('amarillas'))} · {escape(eq2)} {_n(v.get('amarillas'))}")
    return "\n".join(filas)


def bloque_analisis(h: dict, info: dict, dep: str, pr: dict | None, acuerdo: bool | None,
                    eq1: str, eq2: str) -> str:
    prob = 1 / h["justa"]
    neto_100 = 100 * 10_000 * h["ventaja"]
    lineas = [
        "📊 <b>Análisis</b>",
        f"1️⃣ Probabilidad real (Pinnacle, sin su comisión): <b>{prob:.0%}</b> → pasa más o menos "
        f"{round(prob * 100)} de cada 100 veces.",
        f"2️⃣ BetPlay paga {cuota(h['cuota'])} y lo justo es {cuota(h['justa'])}: te paga "
        f"<b>{porcentaje(h['ventaja'])} de más</b>. En 100 apuestas así de $10.000 ganarías en promedio "
        f"~{pesos(neto_100)} netos (no en una sola).",
        f"3️⃣ Monto: ¼ del método Kelly = {porcentaje(h['stake'])} de la banca. Es bajo a propósito, "
        f"para aguantar rachas malas: esta apuesta se pierde {round((1 - prob) * 100)} de cada 100 veces.",
    ]
    lam = pronosticos.esperado(pr, info) if pr else None
    chequeo = descripcion.chequeo_promedio(info, h["oid"], dep, prob, lam)
    if chequeo:
        lineas.append("4️⃣ " + chequeo)
    if pr and (pr.get("local") or {}).get("nombre"):
        lineas.append(texto_estadisticas(pr, eq1, eq2))
    if pronosticos.activo():
        if not pr:
            lineas.append("🤖 Pronóstico: no disponible para este partido.")
        else:
            lineas.append(f"🤖 Pronóstico API-Football: {escape(eq1)} {pr['p1']:.0%} · Empate {pr['px']:.0%} · "
                          f"{escape(eq2)} {pr['p2']:.0%}")
            if acuerdo is True:
                lineas.append("✅ <b>El pronóstico RESPALDA esta apuesta</b> (da igual o más probabilidad que Pinnacle).")
            elif acuerdo is False:
                lineas.append("⚠️ El pronóstico NO la respalda: da menos probabilidad que Pinnacle (más riesgo).")
            else:
                lineas.append("ℹ️ El pronóstico de ganador no aplica a esta apuesta: guíate por las estadísticas de temporada.")
    return "\n".join(lineas)


def bloque_surebet_manual(info: dict, h: dict, eq1: str, eq2: str, dep: str) -> str:
    c = descripcion.contraparte(info, h["oid"], eq1, eq2, dep, h["cuota"])
    if not c:
        return ""
    buena = f" (desde <b>{cuota(c['buena'])}</b> ganas +1 % o más)" if c.get("buena") else ""
    return (f"🔁 <b>¿Surebet con otra casa?</b>\n"
            f"Busca en Wplay, Betsson, Codere u otra casa colombiana:\n"
            f"<b>{escape(c['apuesta'])}</b> (mercado <i>{escape(c['mercado'])}</i>)\n"
            f"Si alguna paga <b>más de {cuota(c['minima'])}</b>, es SUREBET{buena}.\n"
            f"Calcula los montos aquí: {descripcion.CALCULADORA}\n\n")


def msg_valor(p: dict, h: dict, d: dict, cache: dict) -> str:
    eq1, eq2 = equipos(p, cache)
    dep = deporte(p, cache)
    info = cache["mercados"][h["mid"]]
    pr = acuerdo = None
    if dep == "soccer" and pronosticos.activo():
        pr = pronosticos.pronostico(eq1, eq2, p.get("startTime", ""))
        if pr:
            acuerdo = pronosticos.coincide(pr, info, h["oid"], 1 / h["justa"])
    lam = pronosticos.esperado(pr, info) if pr else None
    chequeo = descripcion.chequeo_promedio(info, h["oid"], dep, 1 / h["justa"], lam) or ""
    if "DATO RARO" in chequeo:
        titulo = "🟠 <b>APUESTA PARA REVISAR</b> (dato raro)"
    elif acuerdo:
        titulo = "⭐ <b>APUESTA RECOMENDADA</b>"
    else:
        titulo = "🔵 <b>APUESTA CON VALOR</b>"
    monto = f"{porcentaje(h['stake'])} de tu banca"
    if config.BANCA:
        monto = f"<b>{pesos(config.BANCA * h['stake'])}</b> ({monto})"
    return (f"{titulo}\n{encabezado(p, cache)}\n\n"
            f"👉 Apuesta en BetPlay a:\n<b>{escape(d['apuesta'])}</b>\n"
            f"📍 Búscala en BetPlay en: <i>{escape(d['mercado'])}</i>\n"
            f"✔️ Ganas si: {escape(d['ganas_si'])}\n\n"
            f"💰 Cuota BetPlay: <b>{cuota(h['cuota'])}</b> · 📈 Ventaja: <b>+{porcentaje(h['ventaja'])}</b>\n"
            f"🎯 Cuánto apostar: {monto}\n\n"
            f"{bloque_analisis(h, info, dep, pr, acuerdo, eq1, eq2)}\n\n"
            f"{bloque_surebet_manual(info, h, eq1, eq2, dep)}"
            f"<i>Confirma que BetPlay siga pagando {cuota(h['cuota'])} o más antes de apostar.</i>")


def _pierna(casa: str, apuesta: str, c: float, frac: float) -> tuple[str, bool]:
    if config.MONTO_SUREBET:
        monto = config.MONTO_SUREBET * frac
        return (f"• En <b>{CASAS.get(casa, casa)}</b>: <b>{escape(apuesta)}</b>\n"
                f"   cuota {cuota(c)} → apuesta <b>{pesos(monto)}</b> (si gana recibes {pesos(monto * c)})",
                monto * c > config.TOPE_PREMIO)
    return (f"• En <b>{CASAS.get(casa, casa)}</b>: <b>{escape(apuesta)}</b>\n"
            f"   cuota {cuota(c)} → {porcentaje(frac)} del monto total", False)


def msg_surebet(p: dict, piernas: list[tuple[str, str, float, float]], ganancia: float, cache: dict) -> str:
    lineas, tope = [], False
    for casa, apuesta, c, frac in piernas:
        t, alto = _pierna(casa, apuesta, c, frac)
        lineas.append(t)
        tope |= alto
    extra = ""
    if config.MONTO_SUREBET:
        extra = (f"\n\n💵 Pase lo que pase ganas aprox. <b>{pesos(config.MONTO_SUREBET * ganancia)}</b> "
                 f"sobre {pesos(config.MONTO_SUREBET)}")
    if tope:
        extra += "\n⚠️ Algún premio supera $2.513.952: te retendrían 20 %. Baja el monto."
    cuantas = {2: "LAS DOS", 3: "LAS TRES"}.get(len(piernas), "TODAS LAS")
    return (f"🟢 <b>SUREBET +{porcentaje(ganancia)}</b> (ganancia casi segura)\n"
            f"{encabezado(p, cache)}\n\nHaz {cuantas} apuestas:\n" + "\n".join(lineas) + extra +
            "\n\n<i>Confirma todas las cuotas antes. Apuesta primero la de cuota más alta.</i>")


def cargar_enviadas() -> dict:
    try:
        return json.loads(ENVIADAS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def guardar_enviadas(d: dict) -> None:
    limite = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
    d = {k: v for k, v in d.items() if v >= limite}
    ENVIADAS.parent.mkdir(parents=True, exist_ok=True)
    ENVIADAS.write_text(json.dumps(d, indent=0), encoding="utf-8")


def en_horizonte(p: dict, ahora: datetime) -> bool:
    if p.get("statusId") not in (None, 0, 1):
        return False
    try:
        inicio = datetime.fromisoformat(str(p["startTime"]).replace("Z", "+00:00"))
    except Exception:
        return False
    return ahora + timedelta(minutes=config.MINUTOS_MIN) <= inicio <= ahora + timedelta(days=config.DIAS_MAX)


def mensajes_del_partido(p: dict, cache: dict) -> list[tuple[str, str]]:
    """Lista de (clave, mensaje) para un partido."""
    eq1, eq2 = equipos(p, cache)
    dep = deporte(p, cache)
    salida = []
    for h in analisis.buscar_valor(p, cache["mercados"]):
        d = descripcion.describir(cache["mercados"][h["mid"]], h["oid"], eq1, eq2, dep)
        if d:
            salida.append((f"valor|{p['fixtureId']}|{h['mid']}|{h['oid']}", msg_valor(p, h, d, cache)))
    for h in analisis.buscar_surebets(p, cache["mercados"]):
        info = cache["mercados"][h["mid"]]
        piernas = []
        for oid, (c, casa, frac) in h["reparto"].items():
            d = descripcion.describir(info, oid, eq1, eq2, dep)
            if not d:
                piernas = []
                break
            piernas.append((casa, d["apuesta"], c, frac))
        if piernas:
            salida.append((f"surebet|{p['fixtureId']}|{h['mid']}|", msg_surebet(p, piernas, h["ganancia"], cache)))
    textos = {"1X": f"{eq1} gana o empata", "X2": f"{eq2} gana o empata", "12": "Gana cualquiera (no empate)",
              "1": f"Gana {eq1}", "X": "Empate", "2": f"Gana {eq2}"}
    for h in analisis.buscar_surebets_cruzadas(p, cache.get("doble_oportunidad")):
        piernas = [(casa, textos[res] + (" (Doble oportunidad)" if len(res) == 2 else " (Resultado final)"), c, frac)
                   for casa, res, c, frac in h["piernas"]]
        salida.append((f"cruzada|{p['fixtureId']}|{h['oid']}", msg_surebet(p, piernas, h["ganancia"], cache)))
    return salida


def main() -> int:
    cache = oddspapi.cargar_cache()
    if oddspapi.cache_vencido(cache):
        avisos: list[str] = []
        oddspapi.refrescar_catalogo(cache, avisos)
        oddspapi.guardar_cache(cache)
        ligas = "\n".join(f"• {n}" for n in sorted(cache["nombres_torneos"].values()))
        telegram(f"📋 <b>Ligas vigiladas</b> ({len(cache['nombres_torneos'])})\n{escape(ligas)}"
                 + ("\n\n⚠️ " + escape("\n⚠️ ".join(avisos)) if avisos else ""))

    torneos = sorted(set(cache.get("torneos", {}).values()))
    if not torneos:
        print("No hay ligas configuradas/encontradas")
        return 1
    partidos = oddspapi.cuotas(torneos)
    ahora = datetime.now(timezone.utc)
    partidos = [p for p in partidos if en_horizonte(p, ahora)]
    oddspapi.completar_participantes(cache, partidos)
    oddspapi.guardar_cache(cache)

    enviadas = cargar_enviadas()
    enviados = 0
    try:
        for p in sorted(partidos, key=lambda x: x.get("startTime", "")):
            for clave, texto in mensajes_del_partido(p, cache):
                if clave in enviadas:
                    continue
                telegram(texto)
                enviadas[clave] = ahora.isoformat()
                enviados += 1
    finally:
        guardar_enviadas(enviadas)
    print(f"Partidos revisados: {len(partidos)} | alertas: {enviados} | consultas OddsPapi: {oddspapi.consultas}"
          f" | consultas API-Football: {pronosticos.consultas}")
    return 0


if __name__ == "__main__":
    if "--prueba" in sys.argv:
        telegram("🔔 Bot de valor BetPlay conectado correctamente.")
        sys.exit(0)
    sys.exit(main())

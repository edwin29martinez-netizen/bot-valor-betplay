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


def texto_pronostico(pr: dict | None, eq1: str, eq2: str, acuerdo: bool | None) -> str:
    if not pronosticos.activo():
        return ""
    if not pr:
        return "\n🤖 Pronóstico: no disponible para este partido"
    linea = (f"\n🤖 Pronóstico API-Football: {escape(eq1)} {pr['p1']:.0%} · Empate {pr['px']:.0%} · "
             f"{escape(eq2)} {pr['p2']:.0%}")
    if acuerdo is True:
        linea += "\n✅ <b>El pronóstico RESPALDA esta apuesta</b>"
    elif acuerdo is False:
        linea += "\n⚠️ El pronóstico NO respalda esta apuesta (más riesgo)"
    else:
        linea += "\nℹ️ El pronóstico no aplica a este tipo de apuesta"
    return linea


def msg_valor(p: dict, h: dict, d: dict, cache: dict) -> str:
    eq1, eq2 = equipos(p, cache)
    pr = acuerdo = None
    if deporte(p, cache) == "soccer" and pronosticos.activo():
        pr = pronosticos.pronostico(eq1, eq2, p.get("startTime", ""))
        if pr:
            acuerdo = pronosticos.coincide(pr, cache["mercados"][h["mid"]], h["oid"], 1 / h["justa"])
    titulo = "⭐ <b>APUESTA RECOMENDADA</b>" if acuerdo else "🔵 <b>APUESTA CON VALOR</b>"
    monto = f"{porcentaje(h['stake'])} de tu banca"
    if config.BANCA:
        monto = f"<b>{pesos(config.BANCA * h['stake'])}</b> ({monto})"
    return (f"{titulo}\n{encabezado(p, cache)}\n\n"
            f"👉 Apuesta en BetPlay a:\n<b>{escape(d['apuesta'])}</b>\n"
            f"📍 Búscala en BetPlay en: <i>{escape(d['mercado'])}</i>\n"
            f"✔️ Ganas si: {escape(d['ganas_si'])}\n\n"
            f"💰 Cuota BetPlay: <b>{cuota(h['cuota'])}</b> (lo justo sería {cuota(h['justa'])})\n"
            f"📈 Ventaja: <b>+{porcentaje(h['ventaja'])}</b>\n"
            f"🎯 Cuánto apostar: {monto}"
            f"{texto_pronostico(pr, eq1, eq2, acuerdo)}\n\n"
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

"""Pronósticos de API-Football (plan gratis: 100 consultas/día).

Solo se consultan los partidos de fútbol que ya tienen una alerta de valor,
así se gastan muy pocas consultas.
"""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import datetime, timedelta
from difflib import SequenceMatcher

import requests

BASE = "https://v3.football.api-sports.io"
consultas = 0
_partidos_por_fecha: dict[str, list] = {}
_pronosticos: dict[int, dict | None] = {}
RUIDO = {"fc", "cf", "cd", "sc", "ac", "afc", "club", "de", "del", "la", "el", "the", "sad", "ss", "us"}


def activo() -> bool:
    return bool(os.getenv("APIFOOTBALL_KEY", "").strip())


def _get(ruta: str, **params):
    global consultas
    consultas += 1
    r = requests.get(f"{BASE}/{ruta}", params=params, timeout=40,
                     headers={"x-apisports-key": os.environ["APIFOOTBALL_KEY"].strip()})
    r.raise_for_status()
    data = r.json()
    if data.get("errors"):
        print("API-Football:", data["errors"])
    return data.get("response") or []


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", str(t).lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(w for w in re.findall(r"[a-z0-9]+", t) if w not in RUIDO)


def parecido(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    ta, tb = set(a.split()), set(b.split())
    tokens = len(ta & tb) / min(len(ta), len(tb))
    return max(tokens, SequenceMatcher(None, a, b).ratio())


def buscar_partido(eq1: str, eq2: str, inicio_iso: str) -> int | None:
    try:
        inicio = datetime.fromisoformat(inicio_iso.replace("Z", "+00:00"))
    except Exception:
        return None
    fecha = inicio.date().isoformat()
    if fecha not in _partidos_por_fecha:
        _partidos_por_fecha[fecha] = _get("fixtures", date=fecha, timezone="UTC")
    mejor, puntaje = None, 0.0
    for f in _partidos_por_fecha[fecha]:
        try:
            hora = datetime.fromisoformat(f["fixture"]["date"].replace("Z", "+00:00"))
        except Exception:
            continue
        if abs(hora - inicio) > timedelta(hours=3):
            continue
        p = (parecido(eq1, f["teams"]["home"]["name"]) + parecido(eq2, f["teams"]["away"]["name"])) / 2
        if p > puntaje:
            mejor, puntaje = f["fixture"]["id"], p
    return mejor if puntaje >= 0.6 else None


def _pct(x) -> float:
    try:
        return float(str(x).replace("%", "")) / 100
    except Exception:
        return 0.0


def pronostico(eq1: str, eq2: str, inicio_iso: str) -> dict | None:
    """{'p1','px','p2','consejo','goles'} o None."""
    try:
        fid = buscar_partido(eq1, eq2, inicio_iso)
        if not fid:
            return None
        if fid not in _pronosticos:
            resp = _get("predictions", fixture=fid)
            if not resp:
                _pronosticos[fid] = None
            else:
                pr = resp[0].get("predictions", {})
                pc = pr.get("percent", {}) or {}
                _pronosticos[fid] = {"p1": _pct(pc.get("home")), "px": _pct(pc.get("draw")),
                                     "p2": _pct(pc.get("away")), "consejo": pr.get("advice") or "",
                                     "goles": pr.get("under_over")}
        return _pronosticos[fid]
    except Exception as e:  # el pronóstico es un extra: si falla, la alerta sigue
        print("API-Football no disponible:", e)
        return None


def coincide(pr: dict, info: dict, oid: str, prob_justa: float) -> bool | None:
    """True/False si el pronóstico respalda la apuesta; None si no aplica a ese mercado."""
    tipo, periodo = (info.get("tipo") or "").lower(), (info.get("periodo") or "").lower()
    if periodo not in ("fulltime", "result") or not (pr["p1"] + pr["px"] + pr["p2"]):
        return None
    lado = str(info["resultados"].get(oid, "")).strip().lower().replace(" ", "")
    p1, px, p2 = pr["p1"], pr["px"], pr["p2"]
    prob = None
    if tipo == "1x2":
        prob = {"1": p1, "x": px, "2": p2}.get(lado)
    elif tipo == "doublechance":
        prob = {"1x": p1 + px, "x2": px + p2, "2x": px + p2, "12": p1 + p2}.get(lado)
    elif tipo == "drawnobet" and (p1 + p2):
        prob = {"1": p1 / (p1 + p2), "2": p2 / (p1 + p2)}.get(lado)
    elif tipo == "totals" and pr.get("goles"):
        g = str(pr["goles"])
        if lado in ("over", "under"):
            return (g.startswith("+") and lado == "over") or (g.startswith("-") and lado == "under")
    if prob is None:
        return None
    return prob >= prob_justa

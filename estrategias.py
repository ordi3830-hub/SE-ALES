"""Estrategias (fase 2 y 3), portadas de los Pine Scripts del usuario.

A) TENDENCIA (1h/4h): ruptura de máximos/mínimos de N velas con filtro
   EMA 200; stop por ATR; mitad en TP1 (1R), resto en TP2 (2R).
B) USUARIO (5m, temporalidad original de sus scripts):
   - Failed Breakout: barrido del máximo/mínimo del día anterior que falla.
   - Trampa de liquidez: barre el extremo de N velas y lo recupera con
     mecha dominante y pico de volumen.

Las estrategias devuelven "setups" en la vela CERRADA; el backtest y el
escáner de señales entran en la APERTURA de la vela siguiente.
"""
import numpy as np
import pandas as pd

from indicadores import atr, ema, sma


# ───────────────────────── A) TENDENCIA ─────────────────────────
def setups_tendencia(df: pd.DataFrame, n_break: int = 20, ema_len: int = 200,
                     stop_atr: float = 2.0) -> list:
    """Ruptura de N velas a favor de la EMA200. Stop = cierre -/+ stop_atr*ATR."""
    out = []
    if len(df) < max(ema_len, n_break) + 5:
        return out
    hi = df["high"].rolling(n_break).max().shift(1)
    lo = df["low"].rolling(n_break).min().shift(1)
    e = ema(df["close"], ema_len)
    a = atr(df, 14)
    c = df["close"]
    for i in range(len(df)):
        if np.isnan(hi.iloc[i]) or np.isnan(e.iloc[i]) or np.isnan(a.iloc[i]):
            continue
        if float(c.iloc[i]) > float(hi.iloc[i]) and float(c.iloc[i]) > float(e.iloc[i]):
            out.append({"i": i, "lado": "LONG",
                        "stop": float(c.iloc[i]) - stop_atr * float(a.iloc[i]),
                        "motivo": f"Ruptura de máximos de {n_break} velas con EMA{ema_len} a favor"})
        elif float(c.iloc[i]) < float(lo.iloc[i]) and float(c.iloc[i]) < float(e.iloc[i]):
            out.append({"i": i, "lado": "SHORT",
                        "stop": float(c.iloc[i]) + stop_atr * float(a.iloc[i]),
                        "motivo": f"Ruptura de mínimos de {n_break} velas con EMA{ema_len} en contra"})
    return out


# ─────────────────────── B) ESTRATEGIAS USUARIO ─────────────────
def setups_usuario(df: pd.DataFrame, lookback: int = 20, vol_mult_fb: float = 1.8,
                   vol_mult_trampa: float = 1.5, pen_atr: float = 0.2,
                   margen: float = 0.2) -> list:
    """Failed Breakout diario + Trampa de liquidez, vela a vela.

    Evalúa TODAS las velas (necesario para el backtest). El escáner de
    señales usa solo las de la última vela (lo filtra main.py).
    """
    out = []
    n = len(df)
    if n < lookback + 45:
        return out
    a = atr(df, 14)
    vm = sma(df["volume"], 20)
    o, h, l, c, v = (df[k] for k in ("open", "high", "low", "close", "volume"))
    lo_n = l.shift(1).rolling(lookback).min()   # extremos sin la vela actual
    hi_n = h.shift(1).rolling(lookback).max()

    # Máximo/mínimo del día ANTERIOR para cada vela (fechas UTC)
    fechas = pd.to_datetime(df["time"], unit="ms", utc=True).dt.normalize()
    tmp = pd.DataFrame({"f": fechas.values, "h": h.values, "l": l.values})
    daily = tmp.groupby("f", sort=True).agg(hh=("h", "max"), ll=("l", "min"))
    idx_map = {f: i for i, f in enumerate(daily.index)}
    hh_list = daily["hh"].tolist()
    ll_list = daily["ll"].tolist()
    hi_d = [None] * n
    lo_d = [None] * n
    for i in range(n):
        j = idx_map.get(fechas.iloc[i])
        if j is not None and j >= 1:
            hi_d[i] = hh_list[j - 1]
            lo_d[i] = ll_list[j - 1]

    for i in range(1, n):
        ai = float(a.iloc[i])
        vmi = float(vm.iloc[i])
        if ai != ai or ai <= 0 or vmi != vmi or vmi <= 0:
            continue
        oi = float(o.iloc[i]); hi_ = float(h.iloc[i]); li = float(l.iloc[i])
        ci = float(c.iloc[i]); vi = float(v.iloc[i])
        cuerpo = abs(ci - oi)

        # ── Failed breakout del nivel diario ──
        lod = lo_d[i]
        if lod is not None and li < lod and ci > lod and ci > oi \
                and vi >= vol_mult_fb * vmi and (lod - li) >= pen_atr * ai:
            out.append({"i": i, "lado": "LONG", "stop": li - margen * ai,
                        "motivo": f"Failed breakout: barre el mínimo diario {lod:.6g} y recupera"})
        hid = hi_d[i]
        if hid is not None and hi_ > hid and ci < hid and ci < oi \
                and vi >= vol_mult_fb * vmi and (hi_ - hid) >= pen_atr * ai:
            out.append({"i": i, "lado": "SHORT", "stop": hi_ + margen * ai,
                        "motivo": f"Failed breakout: barre el máximo diario {hid:.6g} y pierde"})

        # ── Trampa de liquidez ──
        lon = lo_n.iloc[i]
        hin = hi_n.iloc[i]
        if lon == lon and vi >= vol_mult_trampa * vmi:
            if li < lon and ci > lon and ci > oi and (min(oi, ci) - li) > cuerpo:
                out.append({"i": i, "lado": "LONG", "stop": li - margen * ai,
                            "motivo": f"Trampa: barre el mínimo de {lookback} velas ({lon:.6g}) y recupera"})
        if hin == hin and vi >= vol_mult_trampa * vmi:
            if hi_ > hin and ci < hin and ci < oi and (hi_ - max(oi, ci)) > cuerpo:
                out.append({"i": i, "lado": "SHORT", "stop": hi_ + margen * ai,
                            "motivo": f"Trampa: barre el máximo de {lookback} velas ({hin:.6g}) y pierde"})
    return out
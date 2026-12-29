"""Construcción del universo líquido de perpetuos USDT (datos reales).

Filtros (todos configurables en .env):
  - Solo símbolos -USDT con contrato activo (status).
  - Volumen 24h (quoteVolume) >= MIN_QUOTE_VOLUME.
  - Spread bid/ask <= MAX_SPREAD_PCT (si el ticker no trae bid/ask,
    el spread es desconocido y el símbolo se conserva, pero se cuenta).
  - TOP_N > 0 limita a los más líquidos por volumen.
"""
import logging
import math

import pandas as pd

log = logging.getLogger("universo")


def _float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def construir(contracts: list, tickers: list, cfg) -> tuple:
    """Devuelve (lista_de_simbolos, DataFrame_informe)."""
    validos = set()
    for c in contracts:
        sym = str(c.get("symbol", ""))
        if not sym.endswith("-USDT"):
            continue
        status = c.get("status")
        if status is not None and str(status) not in ("1", "True", "true"):
            continue
        validos.add(sym)

    filas = []
    sin_spread = 0
    for t in tickers:
        sym = t.get("symbol")
        if sym not in validos:
            continue
        qv = _float(t.get("quoteVolume")) or 0.0
        if qv < cfg.min_quote_volume:
            continue
        bid = _float(t.get("bidPrice"))
        ask = _float(t.get("askPrice"))
        last = _float(t.get("lastPrice"))
        spread = math.nan
        if bid and ask and bid > 0 and ask > 0:
            mid = (bid + ask) / 2
            if mid > 0:
                spread = (ask - bid) / mid * 100
        else:
            sin_spread += 1
        if not math.isnan(spread) and spread > cfg.max_spread_pct:
            continue
        filas.append({
            "symbol": sym,
            "quote_volume_24h": qv,
            "spread_pct": spread,
            "last_price": last,
        })

    df = pd.DataFrame(filas)
    if df.empty:
        return [], df
    df = df.sort_values("quote_volume_24h", ascending=False).reset_index(drop=True)
    if cfg.top_n > 0:
        df = df.head(cfg.top_n).reset_index(drop=True)
    log.info("Universo: %d símbolos (%d sin datos de bid/ask, conservados)",
             len(df), sin_spread)
    return df["symbol"].tolist(), df


def todos(contracts: list) -> list:
    """TODOS los perpetuos -USDT activos del exchange (sin filtros de
    volumen ni spread). Modo "todos" del escáner de señales."""
    out, vistos = [], set()
    for c in contracts:
        sym = str(c.get("symbol", ""))
        if not sym.endswith("-USDT") or sym in vistos:
            continue
        status = c.get("status")
        if status is not None and str(status) not in ("1", "True", "true"):
            continue
        vistos.add(sym)
        out.append(sym)
    log.info("Universo TOTAL: %d perpetuos USDT activos", len(out))
    return out
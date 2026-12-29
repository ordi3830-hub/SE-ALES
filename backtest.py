"""FASE 2: backtest con velas reales de BingX y costes reales.

Reglas (definidas por el usuario):
  - Entrada en la APERTURA de la vela siguiente a la señal.
  - Si stop y objetivo caen en la misma vela -> cuenta como STOP.
  - Comisiones taker reales (0.05%, leídas de los contratos de BingX),
    deslizamiento configurable y funding (constante documentada: BingX no
    expone historial público de funding; se indica en el informe).
  - Ajuste con el primer 70% del periodo y validación con el 30% final.
  - Métricas: operaciones, % aciertos, factor de beneficio, media en R,
    caída máxima. Si ninguna estrategia gana en el 30% final tras costes,
    se reporta y el bot de señales NO la envía.

Uso:
  python backtest.py --symbol BTC-USDT --meses 12
"""
import argparse
import json
import logging
import time
from pathlib import Path

from bingx_client import BingXClient, BingXError, interval_ms
from config import Config
import estrategias
import velas

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("backtest")

FEE_TAKER = 0.0005        # real: takerFeeRate de los contratos BingX
SLIPPAGE_DEF = 0.0002     # 0.02% por lado (configurable)
FUNDING_8H_DEF = 0.0001   # 0.01% por 8h (CONSTANTE documentada, no historial)
TP1_R = 1.0
TP2_R = 2.0


def _r_evento(pos: dict, precio: float, fee: float, slip: float) -> float:
    """R neto de un cierre (por unidad de posición), con fees y funding."""
    dirn = 1 if pos["lado"] == "LONG" else -1
    salida_eff = precio * (1 - slip) if dirn == 1 else precio * (1 + slip)
    coste = fee * (pos["entry"] + salida_eff)
    pnl_unit = (salida_eff - pos["entry"]) * dirn - coste - pos["funding"]
    return pnl_unit / pos["riesgo"] if pos["riesgo"] > 0 else 0.0


def _cerrar(pos, precio, i, motivo, fee, slip, trades):
    trades.append({"op_id": pos["entry_i"], "hora": int(pos["t_hora"]),
                   "r": _r_evento(pos, precio, fee, slip), "frac": pos["frac"],
                   "motivo": motivo, "lado": pos["lado"]})
    return None


def _cerrar_parcial(pos, precio, i, fee, slip, trades):
    """Cierra la mitad en TP1 y mueve el stop a la entrada."""
    trades.append({"op_id": pos["entry_i"], "hora": int(pos["t_hora"]),
                   "r": _r_evento(pos, precio, fee, slip), "frac": pos["frac"] * 0.5,
                   "motivo": "TP1 (parcial)", "lado": pos["lado"]})
    pos = dict(pos)
    pos["frac"] *= 0.5
    pos["stop"] = pos["entry"]
    pos["parcial"] = True
    return pos


def _gestionar(pos, i, t, h, l, fee, slip, funding_8h, trades):
    """Gestiona la posición abierta con la vela i. Devuelve None si se cerró."""
    dirn = 1 if pos["lado"] == "LONG" else -1
    pos = dict(pos)
    # Funding por el tiempo transcurrido DESDE la última comprobación
    t_fund = pos.get("t_fund_last", pos["t_entry"])
    delta_horas = (int(t.iloc[i]) - t_fund) / 3_600_000
    pos["funding"] += (delta_horas / 8.0) * funding_8h * pos["entry"]
    pos["t_fund_last"] = int(t.iloc[i])
    hi, lo = float(h.iloc[i]), float(l.iloc[i])
    stop, tp1, tp2 = pos["stop"], pos["tp1"], pos["tp2"]
    toca_stop = (lo <= stop) if dirn == 1 else (hi >= stop)
    toca_tp1 = (hi >= tp1) if dirn == 1 else (lo <= tp1)
    toca_tp2 = (hi >= tp2) if dirn == 1 else (lo <= tp2)

    if toca_stop and (toca_tp1 or toca_tp2):
        # REGLA DEL USUARIO: stop y objetivo en la misma vela = STOP
        return _cerrar(pos, stop, i, "STOP (st&tp misma vela)", fee, slip, trades)
    if toca_stop:
        return _cerrar(pos, stop, i,
                       "STOP BE" if pos["parcial"] else "STOP", fee, slip, trades)
    if toca_tp2:
        if not pos["parcial"]:
            pos = _cerrar_parcial(pos, tp1, i, fee, slip, trades)
            if pos:
                pos = _cerrar(pos, tp2, i, "TP2", fee, slip, trades)
        else:
            pos = _cerrar(pos, tp2, i, "TP2", fee, slip, trades)
        return pos
    if toca_tp1 and not pos["parcial"]:
        return _cerrar_parcial(pos, tp1, i, fee, slip, trades)
    return pos


def backtestear(df, setups, fee=FEE_TAKER, slip=SLIPPAGE_DEF,
                funding_8h=FUNDING_8H_DEF) -> list:
    """Recorre velas cerradas; cada setup entra en la apertura siguiente."""
    trades = []
    pos = None
    por_bar = {s["i"]: s for s in setups}
    t = df["time"].astype("int64")
    o, h, l = df["open"], df["high"], df["low"]

    for i in range(1, len(df)):
        # 1) Gestionar la posición abierta con la vela i
        if pos is not None:
            pos = _gestionar(pos, i, t, h, l, fee, slip, funding_8h, trades)

        # 2) Entrada: setup en la vela i-1 -> apertura de la vela i
        if pos is None and (i - 1) in por_bar:
            s = por_bar[i - 1]
            entry = float(o.iloc[i])
            entry_eff = entry * (1 + slip) if s["lado"] == "LONG" else entry * (1 - slip)
            stop = float(s["stop"])
            riesgo = abs(entry_eff - stop)
            if riesgo > 0:
                dirn = 1 if s["lado"] == "LONG" else -1
                pos = {"lado": s["lado"], "entry": entry_eff, "riesgo": riesgo,
                       "t_entry": int(t.iloc[i]), "t_hora": int(t.iloc[i]),
                       "t_fund_last": int(t.iloc[i]),
                       "entry_i": i, "stop": stop, "parcial": False, "frac": 1.0,
                       "funding": 0.0,
                       "tp1": entry_eff + dirn * riesgo * TP1_R,
                       "tp2": entry_eff + dirn * riesgo * TP2_R}
                # Gestionar la vela de ENTRADA misma (su high/low puede tocar
                # stop u objetivo: la regla "misma vela = STOP" también aplica)
                if pos is not None:
                    pos = _gestionar(pos, i, t, h, l, fee, slip, funding_8h, trades)

    if pos is not None:
        pos = _cerrar(pos, float(df["close"].iloc[-1]), len(df) - 1,
                      "CIERRE AL FIN", fee, slip, trades)
    return trades


# ───────────────────────── Métricas ─────────────────────────
def metricas(trades: list) -> dict:
    """Agrupa eventos por operación (el parcial y el resto = 1 operación)."""
    ops, horas = {}, {}
    for tr in trades:
        ops[tr["op_id"]] = ops.get(tr["op_id"], 0.0) + tr["r"] * tr["frac"]
        horas.setdefault(tr["op_id"], tr["hora"])
    rs = [ops[k] for k in sorted(ops, key=lambda k: horas[k])]
    if not rs:
        return {"ops": 0, "winrate": 0.0, "pf": 0.0, "media_r": 0.0,
                "total_r": 0.0, "max_dd": 0.0}
    gan = [r for r in rs if r > 0]
    per = [r for r in rs if r <= 0]
    suma_g, suma_p = sum(gan), sum(per)
    if suma_p < 0:
        pf = round(suma_g / abs(suma_p), 2)
    else:
        pf = "inf" if gan else 0.0
    cum = pico = dd = 0.0
    for r in rs:
        cum += r
        pico = max(pico, cum)
        dd = max(dd, pico - cum)
    return {"ops": len(rs), "winrate": round(100.0 * len(gan) / len(rs), 1),
            "pf": pf, "media_r": round(cum / len(rs), 3),
            "total_r": round(cum, 2), "max_dd": round(dd, 2)}


def partir_70_30(trades: list, t_inicio: int, t_fin: int):
    corte = t_inicio + int(0.7 * (t_fin - t_inicio))
    tune = [tr for tr in trades if tr["hora"] < corte]
    valid = [tr for tr in trades if tr["hora"] >= corte]
    return tune, valid


def imprimir_informe(nombre: str, tune: dict, valid: dict, pasa: bool):
    print(f"\n──── {nombre} ────")
    for etiqueta, m in (("Ajuste (primer 70%)", tune), ("Validación (30% final)", valid)):
        print(f"  {etiqueta}: ops={m['ops']}  aciertos={m['winrate']}%  "
              f"PF={m['pf']}  media={m['media_r']}R  total={m['total_r']}R  "
              f"caídaMáx={m['max_dd']}R")
    print(f"  ➜ {'✅ PASA la validación' if pasa else '❌ NO pasa la validación (30% final)'}")


def _fmt_dia(ms: int) -> str:
    import pandas as pd
    return pd.to_datetime(int(ms), unit="ms", utc=True).strftime("%Y-%m-%d")


def ejecutar_backtest(client, cfg, symbol: str, meses: int, fee: float,
                      slip: float, funding: float) -> dict:
    """Backtest de las 3 variantes sobre un símbolo; devuelve el informe."""
    resultados = {}
    planes = [
        ("tendencia_1h", "1h", lambda df: estrategias.setups_tendencia(df)),
        ("tendencia_4h", "4h", lambda df: estrategias.setups_tendencia(df)),
        ("usuario_5m", "5m", lambda df: estrategias.setups_usuario(df)),
    ]
    for nombre, intervalo, fn_setups in planes:
        try:
            df = velas.cargar(cfg, symbol, intervalo)
            if df is None:
                log.info("%s %s: descargando %d meses...", symbol, intervalo, meses)
                velas.descargar_y_guardar(client, cfg, symbol, intervalo, meses)
                df = velas.cargar(cfg, symbol, intervalo)
            if df is None or len(df) < 250:
                n = 0 if df is None else len(df)
                print(f"✘ {nombre}: datos insuficientes ({n} velas)")
                continue
            setups = fn_setups(df)
            trades = backtestear(df, setups, fee=fee, slip=slip, funding_8h=funding)
            t0 = int(df["time"].iloc[0])
            t1 = int(df["time"].iloc[-1])
            tune_tr, valid_tr = partir_70_30(trades, t0, t1)
            tune, valid = metricas(tune_tr), metricas(valid_tr)
            pasa = valid["ops"] > 0 and valid["total_r"] > 0
            imprimir_informe(f"{symbol} · {nombre} · {intervalo}", tune, valid, pasa)
            resultados[nombre] = {"tune": tune, "validacion": valid, "pasa": pasa,
                                  "velas": len(df), "desde": _fmt_dia(t0),
                                  "hasta": _fmt_dia(t1), "setups": len(setups)}
        except (BingXError, Exception) as exc:
            print(f"✘ {nombre}: {exc}")
    return resultados


def main():
    cfg = Config.from_env()
    parser = argparse.ArgumentParser(description="Fase 2: backtest con datos reales")
    parser.add_argument("--symbol", default="BTC-USDT")
    parser.add_argument("--meses", type=int, default=cfg.meses_descarga)
    parser.add_argument("--fee", type=float, default=FEE_TAKER)
    parser.add_argument("--slip", type=float, default=SLIPPAGE_DEF)
    parser.add_argument("--funding", type=float, default=FUNDING_8H_DEF,
                        help="funding por 8h (constante; BingX no expone historial)")
    args = parser.parse_args()
    symbol = args.symbol.upper()

    print("=" * 66)
    print(f"BACKTEST REAL — {symbol} — {args.meses} meses")
    print(f"Costes: fee taker {args.fee * 100:.3f}%/lado · slip {args.slip * 100:.3f}%/lado ·")
    print(f"        funding {args.funding * 100:.3f}%/8h (constante documentada)")
    print("Reglas: entrada en apertura de la vela siguiente · st&tp misma vela = STOP")
    print("=" * 66)

    client = BingXClient(cfg.base_url, cfg.rate_por_segundo, cfg.rate_rafaga,
                         cfg.request_timeout, cfg.max_reintentos)
    resultados = ejecutar_backtest(client, cfg, symbol, args.meses,
                                   args.fee, args.slip, args.funding)

    informe = {"generado_ts": int(time.time()), "symbol": symbol,
               "version_estrategias": estrategias.VERSION,
               "meses": args.meses, "fee": args.fee, "slip": args.slip,
               "funding_8h": args.funding,
               "nota_funding": ("Funding como constante: BingX no expone endpoint "
                                "público de historial (verificado por sondeo)."),
               "estrategias": resultados}
    ruta = Path(cfg.data_dir) / "informe_backtest.json"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(informe, f, ensure_ascii=False, indent=2)
    print(f"\nInforme guardado en {ruta}")

    pasan = [n for n, r in resultados.items() if r["pasa"]]
    if not pasan and resultados:
        print("\n⛔ NINGUNA estrategia gana en el 30% final tras costes.")
        print("   Según tu regla: el bot de señales NO enviará señales de estas")
        print("   estrategias hasta re-validarlas (otros parámetros u otros datos).")
    elif pasan:
        print(f"\n✔ Estrategias validadas: {', '.join(pasan)}")


if __name__ == "__main__":
    main()
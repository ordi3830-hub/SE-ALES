"""CLI de la FASE 1 (datos): universo, velas, funding y estado.

Uso:
  python descargar_datos.py universo [--top 20]
  python descargar_datos.py velas --symbol BTC-USDT,ETH-USDT --intervalos 1h,4h --meses 12
  python descargar_datos.py velas --top 10 --intervalos 1h --meses 12
  python descargar_datos.py funding --symbol BTC-USDT
  python descargar_datos.py estado
"""
import argparse
import logging
import sys
import time

from bingx_client import BingXClient, BingXError
from config import Config
import universo
import velas

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("descargar")


def _cliente(cfg: Config) -> BingXClient:
    return BingXClient(cfg.base_url, cfg.rate_por_segundo, cfg.rate_rafaga,
                       cfg.request_timeout, cfg.max_reintentos)


def cmd_universo(client: BingXClient, cfg: Config, top: int):
    log.info("Descargando contratos y tickers...")
    contracts = client.contracts()
    tickers = client.tickers()
    print(f"Contratos perpetuos: {len(contracts)} | Tickers 24h: {len(tickers)}")
    cfg_tmp = Config.from_env()
    cfg_tmp.top_n = top if top > 0 else cfg.top_n
    syms, df = universo.construir(contracts, tickers, cfg_tmp)
    if df.empty:
        print("Universo vacío: revisa MIN_QUOTE_VOLUME / MAX_SPREAD_PCT.")
        return
    print(f"\nUniverso líquido: {len(syms)} símbolos "
          f"(volumen 24h >= {cfg_tmp.min_quote_volume:,.0f} USDT, "
          f"spread <= {cfg_tmp.max_spread_pct}%)")
    muestra = df.head(top if top > 0 else 20)
    print(muestra.to_string(index=False,
                            formatters={"quote_volume_24h": "{:,.0f}".format,
                                        "spread_pct": "{:.4f}".format,
                                        "last_price": "{:.6g}".format}))
    print(f"\nPeticiones restantes del rate limit (última lectura): {client.remain}")


def cmd_velas(client: BingXClient, cfg: Config, symbols_arg: str,
              intervalos: str, meses: int, top: int):
    interval_list = [x.strip() for x in intervalos.split(",") if x.strip()]
    if symbols_arg:
        symbols = [x.strip().upper() for x in symbols_arg.split(",") if x.strip()]
    elif top > 0:
        cfg_tmp = Config.from_env()
        cfg_tmp.top_n = top
        syms, _ = universo.construir(client.contracts(), client.tickers(), cfg_tmp)
        symbols = syms[:top]
        print(f"Tomando los {len(symbols)} más líquidos: {', '.join(symbols)}")
    else:
        print("Indica --symbol o --top. Ejemplo: --symbol BTC-USDT --intervalos 1h")
        return
    ok = fail = 0
    for sym in symbols:
        for iv in interval_list:
            try:
                stats = velas.descargar_y_guardar(client, cfg, sym, iv, meses)
                print(f"✔ {stats['symbol']} {stats['interval']}: {stats['velas']} velas "
                      f"({stats['desde']} -> {stats['hasta']} UTC) -> {stats['ruta']}")
                ok += 1
            except (BingXError, Exception) as exc:
                print(f"✘ {sym} {iv}: {exc}")
                fail += 1
            time.sleep(0.1)
    print(f"\nDescarga terminada: {ok} archivos OK, {fail} fallos.")
    print(f"Peticiones restantes del rate limit: {client.remain}")


def cmd_funding(client: BingXClient, cfg: Config, symbol: str):
    print(f"Funding rate ACTUAL de {symbol} (endpoint real de BingX):")
    try:
        fr = client.funding_rate(symbol)
        print(f"  {fr}")
    except BingXError as exc:
        print(f"  Error: {exc}")
    now_ms = int(time.time() * 1000)
    start_ms = now_ms - int(cfg.meses_descarga * 30.44 * 86_400_000)
    print(f"\nIntentando historial de funding ({cfg.meses_descarga} meses)...")
    data, nota = client.funding_historico(symbol, start_ms, now_ms)
    if data:
        print(f"  ✔ Historial disponible: {len(data)} registros. Muestra: {data[0]}")
    else:
        print(f"  ✘ {nota}")


def cmd_estado(cfg: Config):
    files = velas.listado(cfg)
    if not files:
        print("Todavía no hay velas descargadas. Usa el subcomando 'velas'.")
        return
    print(f"Archivos en {cfg.data_dir}/parquet ({len(files)}):")
    for f in files:
        print(f"  - {f}")


def main():
    cfg = Config.from_env()
    parser = argparse.ArgumentParser(description="Fase 1: datos de BingX")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_uni = sub.add_parser("universo", help="Muestra el universo líquido")
    p_uni.add_argument("--top", type=int, default=0)

    p_vel = sub.add_parser("velas", help="Descarga velas cerradas a Parquet")
    p_vel.add_argument("--symbol", default="")
    p_vel.add_argument("--intervalos", default="1h,4h")
    p_vel.add_argument("--meses", type=int, default=cfg.meses_descarga)
    p_vel.add_argument("--top", type=int, default=0)

    p_fun = sub.add_parser("funding", help="Funding actual e intento de historial")
    p_fun.add_argument("--symbol", default="BTC-USDT")

    sub.add_parser("estado", help="Lista los archivos descargados")

    args = parser.parse_args()
    client = _cliente(cfg)
    try:
        if args.cmd == "universo":
            cmd_universo(client, cfg, args.top)
        elif args.cmd == "velas":
            cmd_velas(client, cfg, args.symbol, args.intervalos, args.meses, args.top)
        elif args.cmd == "funding":
            cmd_funding(client, cfg, args.symbol.upper())
        elif args.cmd == "estado":
            cmd_estado(cfg)
    except BingXError as exc:
        print(f"ERROR de BingX: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
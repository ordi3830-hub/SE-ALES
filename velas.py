"""Descarga de velas CERRADAS de BingX y almacenamiento en Parquet.

- Pagination con klines_rango (máx. 1440 velas por petición, límite real).
- La última vela se descarta si aún está en formación (solo velas cerradas).
- Un archivo Parquet por (símbolo, temporalidad) dentro de DATA_DIR/parquet.
"""
import logging
import time
from pathlib import Path

import pandas as pd

from bingx_client import BingXError, interval_ms

log = logging.getLogger("velas")

COLUMNAS = ["time", "open", "high", "low", "close", "volume"]


def ruta_parquet(data_dir: str, symbol: str, interval: str) -> Path:
    safe = str(symbol).replace("/", "_")
    return Path(data_dir) / "parquet" / f"{safe}_{interval}.parquet"


def normalizar(klines: list) -> pd.DataFrame:
    """Convierte la respuesta de BingX en DataFrame limpio y ordenado."""
    df = pd.DataFrame(klines)
    if df.empty:
        return pd.DataFrame(columns=COLUMNAS)
    for col in COLUMNAS:
        if col not in df.columns:
            df[col] = pd.NA
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["time", "close"])
    df = (df.sort_values("time")
            .drop_duplicates(subset="time")
            .reset_index(drop=True))
    df["time"] = df["time"].astype("int64")
    return df[COLUMNAS]


def quitar_vela_en_formacion(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """Descarta la última vela si su cierre aún no ha ocurrido."""
    if df.empty:
        return df
    now_ms = int(time.time() * 1000)
    if int(df["time"].iloc[-1]) + interval_ms(interval) > now_ms:
        return df.iloc[:-1].reset_index(drop=True)
    return df


def descargar_y_guardar(client, cfg, symbol: str, interval: str,
                        meses: int = None) -> dict:
    """Descarga `meses` de velas de (symbol, interval) y las guarda."""
    meses = meses or cfg.meses_descarga
    now_ms = int(time.time() * 1000)
    start_ms = now_ms - int(meses * 30.44 * 86_400_000)
    klines = client.klines_rango(symbol, interval, start_ms, now_ms,
                                 paso=cfg.kline_max_request)
    df = quitar_vela_en_formacion(normalizar(klines), interval)
    if df.empty:
        raise BingXError(f"{symbol} {interval}: BingX no devolvió velas")
    ruta = ruta_parquet(cfg.data_dir, symbol, interval)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(ruta, index=False)
    desde = pd.to_datetime(int(df["time"].iloc[0]), unit="ms", utc=True)
    hasta = pd.to_datetime(int(df["time"].iloc[-1]), unit="ms", utc=True)
    stats = {
        "symbol": symbol,
        "interval": interval,
        "velas": len(df),
        "desde": desde.strftime("%Y-%m-%d %H:%M"),
        "hasta": hasta.strftime("%Y-%m-%d %H:%M"),
        "ruta": str(ruta),
    }
    log.info("%s %s: %d velas (%s -> %s UTC)", symbol, interval,
             stats["velas"], stats["desde"], stats["hasta"])
    return stats


def cargar(cfg, symbol: str, interval: str):
    """Carga un DataFrame guardado, o None si no existe."""
    ruta = ruta_parquet(cfg.data_dir, symbol, interval)
    if not ruta.exists():
        return None
    return pd.read_parquet(ruta)


def listado(cfg) -> list:
    """Nombres 'SYMBOL_INTERVAL' disponibles en el almacenamiento."""
    p = Path(cfg.data_dir) / "parquet"
    if not p.exists():
        return []
    return sorted(x.stem for x in p.glob("*.parquet"))
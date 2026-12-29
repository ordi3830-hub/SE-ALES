"""Indicadores técnicos (pandas), equivalentes a ta.* de Pine."""
import numpy as np
import pandas as pd


def sma(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(length).mean()


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    return pd.concat([high - low, (high - prev_close).abs(),
                      (low - prev_close).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """ATR con suavizado de Wilder, como ta.atr() en Pine."""
    return true_range(df).ewm(alpha=1.0 / length, adjust=False).mean()


def highest(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(length).max()


def lowest(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(length).min()


def adx(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """ADX con suavizado de Wilder, como ta.dmi() en Pine."""
    high, low, close = df["high"], df["low"], df["close"]
    up = high.diff()
    down = -low.diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    atr_ = true_range(df).ewm(alpha=1.0 / length, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1.0 / length, adjust=False).mean() / atr_.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(alpha=1.0 / length, adjust=False).mean() / atr_.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1.0 / length, adjust=False).mean()


def roc(close: pd.Series, length: int) -> pd.Series:
    """Cambio porcentual a `length` velas (como ta.roc)."""
    return (close / close.shift(length) - 1) * 100


def rsi(close: pd.Series, length: int = 14) -> pd.Series:
    """RSI de Wilder, como ta.rsi() en Pine."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    avg_loss = loss.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out = 100.0 - 100.0 / (1.0 + rs)
    # avg_loss == 0 con ganancias -> RSI 100 (como Pine)
    out = out.where(avg_loss != 0.0, 100.0)
    return out.where(avg_gain.notna() | avg_loss.notna(), np.nan)
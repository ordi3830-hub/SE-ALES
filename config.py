"""Configuración del proyecto vía variables de entorno.

Fase 1 (datos): universo, descarga y límites de peticiones.
Las fases 2-4 (backtest, señales, Telegram) ampliarán este archivo.
"""
import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _s(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def _i(key: str, default: int) -> int:
    raw = os.getenv(key)
    try:
        return int(raw) if raw not in (None, "") else default
    except ValueError:
        return default


def _f(key: str, default: float) -> float:
    raw = os.getenv(key)
    try:
        return float(raw) if raw not in (None, "") else default
    except ValueError:
        return default


def _bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw in (None, ""):
        return default
    return raw.strip().lower() in ("1", "true", "yes", "si", "s", "on")


@dataclass
class Config:
    # Infraestructura
    base_url: str = "https://open-api.bingx.com"
    data_dir: str = "datos"
    # Telegram (fase 3)
    tg_token: str = ""
    tg_chat: str = ""
    # Rate limits: medido en sondeo real (dic. 2026) las cabeceras
    # X-RateLimit indican ~300 peticiones por ventana de 10 s por IP.
    # Usamos un margen conservador en el cliente.
    rate_por_segundo: float = 15.0
    rate_rafaga: int = 20
    request_timeout: int = 20
    max_reintentos: int = 3
    # Universo (todo configurable)
    min_quote_volume: float = 5_000_000.0   # volumen 24h mínimo (USDT)
    max_spread_pct: float = 0.10            # spread máximo (bid/ask, %)
    top_n: int = 0                          # 0 = todos los que pasen el filtro
    # Datos
    kline_max_request: int = 1440           # límite medido de BingX por petición
    meses_descarga: int = 12
    # Fase 3: señales y tamaño de posición
    capital_usdt: float = 1000.0            # capital de referencia para el tamaño
    riesgo_pct: float = 1.0                 # % arriesgado por señal
    apal_max: float = 2.0                   # apalancamiento nocional máximo (2x)
    max_senales_dia: int = 10               # tope diario de señales
    top_senales_ciclo: int = 3              # mejores señales por ciclo (0 = todas)
    scan_interval: int = 300                # segundos entre barridos
    top_n_senales: int = 30                 # símbolos escaneados para señales
    universo_modo: str = "todos"            # "todos" (TODAS las monedas) | "liquido" (filtrado)
    # Fase 3: SQLite (volumen de Railway)
    db_path: str = "datos/senales.db"
    # Fase 3: informe de backtest (validación de estrategias)
    requiere_backtest: bool = True          # False = enviar señales sin validación (bajo tu responsabilidad)
    auto_backtest: bool = True             # generar el informe automáticamente si falta
    backtest_symbol: str = "BTC-USDT"      # símbolo del backtest automático
    backtest_meses: int = 12               # meses de histórico del backtest automático

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            base_url=_s("BINGX_BASE_URL", "https://open-api.bingx.com"),
            data_dir=_s("DATA_DIR", "datos"),
            tg_token=_s("TELEGRAM_BOT_TOKEN"),
            tg_chat=_s("TELEGRAM_CHAT_ID"),
            rate_por_segundo=max(0.5, _f("RATE_POR_SEGUNDO", 15.0)),
            rate_rafaga=max(1, _i("RATE_RAFAGA", 20)),
            request_timeout=max(5, _i("REQUEST_TIMEOUT", 20)),
            max_reintentos=max(1, _i("MAX_REINTENTOS", 3)),
            min_quote_volume=_f("MIN_QUOTE_VOLUME", 5_000_000.0),
            max_spread_pct=_f("MAX_SPREAD_PCT", 0.10),
            top_n=max(0, _i("TOP_N", 0)),
            kline_max_request=min(1440, max(100, _i("KLINE_MAX_REQUEST", 1440))),
            meses_descarga=max(1, _i("MESES_DESCARGA", 12)),
            capital_usdt=max(0.0, _f("CAPITAL_USDT", 1000.0)),
            riesgo_pct=max(0.1, _f("RIESGO_PCT", 1.0)),
            apal_max=max(1.0, _f("APALANCAMIENTO_MAX", 2.0)),
            max_senales_dia=max(1, _i("MAX_SENALES_DIA", 10)),
            top_senales_ciclo=max(0, _i("TOP_SENALES_CICLO", 3)),
            scan_interval=max(60, _i("SCAN_INTERVAL", 300)),
            top_n_senales=max(0, _i("TOP_N_SENALES", 30)),
            universo_modo=_s("UNIVERSO_MODO", "todos").strip().lower(),
            db_path=_s("DB_PATH", "datos/senales.db"),
            requiere_backtest=_bool("REQUIERE_BACKTEST", True),
            auto_backtest=_bool("AUTO_BACKTEST", True),
            backtest_symbol=_s("BACKTEST_SYMBOL", "BTC-USDT").upper() or "BTC-USDT",
            backtest_meses=max(1, _i("BACKTEST_MESES", 12)),
        )
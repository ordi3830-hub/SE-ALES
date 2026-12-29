"""Cliente PÚBLICO de BingX (sin claves API, sin órdenes: solo lectura).

Hechos verificados empíricamente (sondeo real, dic. 2026):
  - klines: máximo 1440 velas por petición (error 109400 si se excede).
  - Rate limit ≈ 300 peticiones por ventana de 10 s por IP
    (cabeceras X-RateLimit-Requests-Remain / -Expire).
  - klines admite startTime/endTime y devuelve velas en orden ascendente.
  - Funding rate actual: /openApi/swap/v2/quote/fundingRate (funciona).
  - Historial de funding: NO se encontró endpoint público (se intenta
    automáticamente y, si no existe, se reporta con honestidad).

El cliente incluye un limitador de tokens (rate limiter) y backoff
automático ante 429/5xx/errores de red para respetar esos límites.
"""
import logging
import time

import requests

log = logging.getLogger("bingx")

INTERVALOS_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000,
    "30m": 1_800_000, "1h": 3_600_000, "2h": 7_200_000, "4h": 14_400_000,
    "6h": 21_600_000, "8h": 28_800_000, "12h": 43_200_000, "1d": 86_400_000,
}


def interval_ms(interval: str) -> int:
    return INTERVALOS_MS.get(interval, 300_000)


class RateLimiter:
    """Bucket de tokens. clock/sleep inyectables para poder testear."""

    def __init__(self, por_segundo: float, rafaga: int = None,
                 clock=time.monotonic, sleep=time.sleep):
        self.por_segundo = float(por_segundo)
        self.capacidad = float(rafaga or max(1, int(por_segundo)))
        self.tokens = self.capacidad
        self.actualizado = clock()
        self.clock = clock
        self.sleep = sleep

    def adquirir(self, cantidad: float = 1.0) -> None:
        """Bloquea hasta haber tokens suficientes (respetando la tasa)."""
        while True:
            ahora = self.clock()
            self.tokens = min(self.capacidad,
                              self.tokens + (ahora - self.actualizado) * self.por_segundo)
            self.actualizado = ahora
            if self.tokens >= cantidad:
                self.tokens -= cantidad
                return
            self.sleep((cantidad - self.tokens) / self.por_segundo)


class BingXError(Exception):
    """Error de la API o de red de BingX."""


class BingXClient:
    def __init__(self, base_url: str = "https://open-api.bingx.com",
                 rate_por_segundo: float = 15.0, rafaga: int = 20,
                 timeout: int = 20, max_reintentos: int = 3):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_reintentos = max_reintentos
        self.limiter = RateLimiter(rate_por_segundo, rafaga)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "bingx-senales-bot/1.0 (solo lectura)"})
        self.remain = None  # cabecera X-RateLimit-Requests-Remain de la última llamada

    # ── Base ────────────────────────────────────────────────────────
    def _get(self, path: str, params: dict = None):
        params = params or {}
        url = self.base_url + path
        for intento in range(self.max_reintentos):
            self.limiter.adquirir()
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                if intento == self.max_reintentos - 1:
                    raise BingXError(f"Error de red en {path}: {exc}") from exc
                time.sleep(2 ** intento)
                continue
            remain = r.headers.get("X-RateLimit-Requests-Remain")
            if remain is not None:
                try:
                    self.remain = int(remain)
                except ValueError:
                    pass
            if r.status_code == 429:
                retry = r.headers.get("Retry-After")
                espera = float(retry) if retry else 5.0 * (intento + 1)
                log.warning("429 en %s; espero %.1fs", path, espera)
                time.sleep(espera)
                continue
            if r.status_code >= 500:
                if intento == self.max_reintentos - 1:
                    raise BingXError(f"HTTP {r.status_code} en {path}")
                time.sleep(2 ** intento)
                continue
            try:
                data = r.json()
            except ValueError as exc:
                raise BingXError(f"JSON inválido en {path}") from exc
            code = data.get("code") if isinstance(data, dict) else None
            if code is not None and code not in (0, "0"):
                raise BingXError(f"{path} -> [{code}] {data.get('msg')}")
            return data.get("data", data) if isinstance(data, dict) else data
        raise BingXError(f"{path}: número máximo de reintentos alcanzado")

    # ── Endpoints públicos ──────────────────────────────────────────
    def contratos(self) -> list:
        data = self._get("/openApi/swap/v2/quote/contracts")
        return data if isinstance(data, list) else []

    def contracts(self) -> list:
        """Alias en inglés de contratos() — main.py y descargar_datos.py
        llaman client.contracts(); sin este alias el barrido crasheaba con
        AttributeError antes de analizar ningún símbolo."""
        return self.contratos()

    def tickers(self) -> list:
        data = self._get("/openApi/swap/v2/quote/ticker")
        return data if isinstance(data, list) else []

    def klines(self, symbol: str, interval: str, limit: int = None,
               start_ms: int = None, end_ms: int = None) -> list:
        params = {"symbol": symbol, "interval": interval}
        if limit:
            params["limit"] = min(int(limit), 1440)
        if start_ms:
            params["startTime"] = int(start_ms)
        if end_ms:
            params["endTime"] = int(end_ms)
        data = self._get("/openApi/swap/v2/quote/klines", params)
        return data if isinstance(data, list) else []

    def klines_rango(self, symbol: str, interval: str,
                     start_ms: int, end_ms: int, paso: int = 999) -> list:
        """Descarga paginada de un rango.

        Verificado por sondeo: BingX devuelve como máximo ~999 velas por
        petición y prioriza las MÁS RECIENTES dentro de [startTime,
        endTime], por eso la paginación camina HACIA ATRÁS usando
        endTime = (primera vela de la página - 1). La API exige que
        endTime > startTime (error 109400 si no), así que la ventana se
        recorta cerca del inicio en vez de inválida.
        """
        paso_ms = interval_ms(interval)
        cap = min(int(paso), 999)  # tope efectivo observado de la API
        out, vistos = [], set()
        cursor_end = int(end_ms)
        limite = int(start_ms)
        for _ in range(5000):  # guarda anti-bucle
            if cursor_end <= limite:
                cursor_end = limite + paso_ms - 1  # ventana mínima válida
            pagina = self.klines(symbol, interval, limit=paso,
                                 start_ms=limite, end_ms=cursor_end)
            if not pagina:
                break
            for k in pagina:
                t = int(k.get("time", 0))
                if t >= limite and t not in vistos:
                    vistos.add(t)
                    out.append(k)
            if len(pagina) < cap:
                break  # ventana agotada: la API devolvió todas sus velas
            primero = int(pagina[0].get("time", 0))
            nuevo = primero - paso_ms
            if nuevo < limite:
                nuevo = limite + paso_ms - 1
            if nuevo >= cursor_end:
                break  # sin progreso: parar
            cursor_end = nuevo
        out.sort(key=lambda k: int(k.get("time", 0)))
        return out

    def funding_rate(self, symbol: str) -> dict:
        """Funding rate actual (endpoint verificado en sondeo real)."""
        data = self._get("/openApi/swap/v2/quote/fundingRate", {"symbol": symbol})
        return data if isinstance(data, dict) else {}

    def funding_historico(self, symbol: str, start_ms: int, end_ms: int):
        """Intenta el historial de funding en rutas candidatas.

        Devuelve (lista, nota). Si BingX no expone endpoint público de
        historial, devuelve ([], nota explicativa) SIN inventar datos.
        """
        candidatos = [
            ("/openApi/swap/v2/quote/fundingRateHistory",
             {"symbol": symbol, "startTime": start_ms, "endTime": end_ms, "limit": 1000}),
            ("/openApi/swap/v1/quote/fundingRateHistory",
             {"symbol": symbol, "startTime": start_ms, "endTime": end_ms}),
            ("/openApi/swap/v2/quote/funding-history",
             {"symbol": symbol, "startTime": start_ms, "endTime": end_ms}),
        ]
        for ruta, params in candidatos:
            try:
                data = self._get(ruta, params)
                if isinstance(data, list) and data:
                    return data, None
            except BingXError:
                continue
        return [], ("Endpoint público de historial de funding no encontrado "
                    "(verificado por sondeo). Para el backtest se usará el "
                    "funding actual o una constante configurable, indicado "
                    "claramente en el informe.")

    def profundidad(self, symbol: str, limit: int = 5) -> dict:
        data = self._get("/openApi/swap/v2/quote/depth",
                         {"symbol": symbol, "limit": limit})
        return data if isinstance(data, dict) else {}
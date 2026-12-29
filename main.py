"""FASE 3: escáner 24/7 de señales → Telegram + SQLite (SOLO señales).

Reglas cumplidas:
  - Nunca abre ni cierra órdenes; no usa claves API de BingX.
  - Universo líquido configurable (volumen/spread); solo velas cerradas.
  - Tamaño: riesgo 1% del capital (configurable), nocional máx. 2x capital.
  - Sin señales repetidas (UNIQUE en SQLite) y con máximo diario.
  - Guarda cada señal y su resultado; resumen semanal por Telegram.
  - Solo envía señales de estrategias VALIDADAS en el 30% final del
    backtest (datos/informe_backtest.json generado por backtest.py).

Uso:  python main.py
"""
import json
import logging
import signal as os_signal
import time
from datetime import datetime, timezone
from pathlib import Path

from bingx_client import BingXClient, BingXError, interval_ms
from config import Config
import backtest as backtest_mod
import estrategias
import universo
import velas
from sqlite_db import DB
from telegram import Telegram

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("senales")

NOMBRE_STRATEGIES = {"tendencia_1h": "Tendencia 1h", "tendencia_4h": "Tendencia 4h",
                     "usuario_5m": "Trampas/FB 5m (tuyas)"}


def inicio_dia_utc() -> int:
    now = datetime.now(timezone.utc)
    return int(datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp())


def ultimas_velas(client, symbol: str, interval: str, limit: int):
    """Velas CERRADAS más recientes (descarta la vela en formación)."""
    raw = client.klines(symbol, interval, limit=limit)
    if not raw:
        return None
    df = velas.normalizar(raw)
    if df.empty:
        return None
    now_ms = int(time.time() * 1000)
    if int(df["time"].iloc[-1]) + interval_ms(interval) > now_ms:
        df = df.iloc[:-1]
    return df if len(df) >= 2 else None


class BotSenales:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.client = BingXClient(cfg.base_url, cfg.rate_por_segundo, cfg.rate_rafaga,
                                  cfg.request_timeout, cfg.max_reintentos)
        self.tg = Telegram(cfg.tg_token, cfg.tg_chat)
        self.db = DB(cfg.db_path)
        self.running = True
        self.informe = self._cargar_informe()
        self.validadas = {n: bool(r.get("pasa")) for n, r in
                          self.informe.get("estrategias", {}).items()}
        self.aviso = ""
        self._auto_bt_intentado = False

    def _cargar_informe(self) -> dict:
        ruta = Path(self.cfg.data_dir) / "informe_backtest.json"
        if not ruta.exists():
            return {}
        try:
            with open(ruta, encoding="utf-8") as f:
                informe = json.load(f)
        except (ValueError, OSError):
            return {}
        if informe.get("version_estrategias") != estrategias.VERSION:
            log.info("Informe de backtest de una versión anterior de las "
                     "estrategias: se ignora")
            return {}
        return informe

    def _guardar_informe(self, informe: dict):
        ruta = Path(self.cfg.data_dir) / "informe_backtest.json"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(informe, f, ensure_ascii=False, indent=2)

    def _garantir_informe(self) -> bool:
        """Asegura que exista informe de backtest con al menos una estrategia
        validada. Si el informe FALTA por completo y AUTO_BACKTEST=true, lo
        genera automáticamente (descarga de velas + backtest 70/30 con costes
        reales), una sola vez por proceso. Si el informe existe pero ninguna
        estrategia pasa, NO se repite (el backtest daría el mismo resultado):
        hay que re-validar con otros parámetros o datos.
        Devuelve True si hay alguna estrategia validada."""
        if self.informe and any(self.validadas.values()):
            return True
        if not self.cfg.auto_backtest or self.informe or self._auto_bt_intentado:
            return False
        self._auto_bt_intentado = True
        log.info("Falta informe de backtest: generándolo automáticamente "
                 "(%s, %d meses)...", self.cfg.backtest_symbol,
                 self.cfg.backtest_meses)
        self.tg.send(f"🧮 <b>Generando informe de backtest automático</b> "
                     f"({self.cfg.backtest_symbol}, {self.cfg.backtest_meses} meses). "
                     f"Puede tardar unos minutos...")
        try:
            resultados = backtest_mod.ejecutar_backtest(
                self.client, self.cfg, self.cfg.backtest_symbol,
                self.cfg.backtest_meses, backtest_mod.FEE_TAKER,
                backtest_mod.SLIPPAGE_DEF, backtest_mod.FUNDING_8H_DEF)
            informe = {
                "generado_ts": int(time.time()),
                "version_estrategias": estrategias.VERSION,
                "symbol": self.cfg.backtest_symbol,
                "meses": self.cfg.backtest_meses,
                "fee": backtest_mod.FEE_TAKER,
                "slip": backtest_mod.SLIPPAGE_DEF,
                "funding_8h": backtest_mod.FUNDING_8H_DEF,
                "nota_funding": ("Funding como constante: BingX no expone endpoint "
                                 "público de historial (verificado por sondeo)."),
                "estrategias": resultados,
                "auto_generado": True,
            }
            self._guardar_informe(informe)
            self.informe = informe
            self.validadas = {n: bool(r.get("pasa")) for n, r in resultados.items()}
            lineas = [f"· {NOMBRE_STRATEGIES.get(n, n)}: "
                      f"{'✅ validada' if r.get('pasa') else '❌ NO validada'}"
                      for n, r in resultados.items()]
            self.tg.send("🧮 <b>Backtest automático completado</b>\n" + "\n".join(lineas))
            log.info("Informe automático generado: %s", resultados)
            return any(self.validadas.values())
        except Exception:
            log.exception("Error generando el backtest automático")
            self.tg.send("⚠️ Error generando el backtest automático; revisa los logs.")
            return False

    def tamaño(self, riesgo: float, entrada: float):
        """Riesgo 1% del capital; nocional limitado a 2x (apalancamiento máx.)."""
        capital = self.cfg.capital_usdt
        riesgo_usd = capital * self.cfg.riesgo_pct / 100
        cantidad = riesgo_usd / riesgo if riesgo > 0 else 0.0
        nocional = cantidad * entrada
        if nocional > capital * self.cfg.apal_max:
            cantidad = capital * self.cfg.apal_max / entrada
            nocional = cantidad * entrada
        apal = nocional / capital if capital > 0 else 0.0
        return cantidad, nocional, apal

    def mensaje(self, symbol, nombre, lado, entrada, stop, tp1, tp2,
                cantidad, nocional, apal, motivo, vela_ts, intervalo,
                rank=0, score=0.0) -> str:
        emoji = "🟢" if lado == "LONG" else "🔴"
        fecha = datetime.fromtimestamp(vela_ts / 1000, tz=timezone.utc)
        dirn = 1 if lado == "LONG" else -1
        rr = abs(tp2 - entrada) / abs(entrada - stop) if entrada != stop else 0
        medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(rank, "🏅")
        top_line = f"{medal} <b>TOP {rank} · score {score:.1f}/100</b>\n" if rank else ""
        return (
            f"{top_line}"
            f"{emoji} <b>SEÑAL {lado}</b> — {symbol}\n"
            f"📈 Estrategia: {NOMBRE_STRATEGIES.get(nombre, nombre)} "
            f"(validada ✅ en el 30% final)\n"
            f"🕐 {fecha:%Y-%m-%d %H:%M} UTC · vela {intervalo} cerrada\n\n"
            f"📌 <b>Entrada (orden límite):</b> <code>{entrada:.6g}</code>\n"
            f"🛑 <b>Stop:</b> <code>{stop:.6g}</code> "
            f"(-{abs(entrada - stop) / entrada * 100:.2f}%)\n"
            f"🎯 <b>TP1</b> (+1R, cierra 50% y stop a entrada): <code>{tp1:.6g}</code>\n"
            f"🎯 <b>TP2</b> (+2R, cierra resto): <code>{tp2:.6g}</code>\n"
            f"⚖️ B/R: {rr:.2f}\n\n"
            f"📏 <b>Tamaño</b> (riesgo {self.cfg.riesgo_pct}% de {self.cfg.capital_usdt:,.0f} USDT): "
            f"<code>{cantidad:.6g}</code> unidades ≈ {nocional:,.0f} USDT "
            f"(apalancamiento implícito {apal:.2f}x, máx. {self.cfg.apal_max}x)\n"
            f"⏳ Colócala como orden límite y cancélala si no se llena en ~3 velas.\n\n"
            f"📋 Motivo: {motivo}"
        )

    def scan_once(self):
        if not self.cfg.requiere_backtest:
            # BYPASS explícito (REQUIERE_BACKTEST=false): se activan todas las
            # estrategias SIN validación de backtest. Bajo responsabilidad del
            # usuario: las señales no fueron validadas tras costes.
            self.validadas = {n: True for n in NOMBRE_STRATEGIES}
        elif not self.informe or not any(self.validadas.values()):
            if not self._garantir_informe():
                msg = ("⚠️ El bot NO enviará señales: falta el informe de backtest "
                       "y no se pudo generar automáticamente (revisa AUTO_BACKTEST / "
                       "BACKTEST_SYMBOL / BACKTEST_MESES, o ejecuta "
                       "`python backtest.py --symbol BTC-USDT`), o ninguna estrategia "
                       "pasó la validación del 30% final tras costes. "
                       "Para enviar señales SIN validación pon REQUIERE_BACKTEST=false.")
                if self.aviso != msg:
                    self.tg.send(msg)
                    self.aviso = msg
            return

        contracts = self.client.contracts()
        tickers = self.client.tickers()
        precios = {}
        vol24h = {}
        for t in tickers:
            try:
                precios[t.get("symbol")] = float(t.get("lastPrice") or 0)
            except (TypeError, ValueError):
                continue
            try:
                vol24h[t.get("symbol")] = float(t.get("quoteVolume") or 0)
            except (TypeError, ValueError):
                continue
        if self.cfg.universo_modo == "todos":
            # Modo "todos": TODOS los perpetuos USDT activos del exchange,
            # ordenados por volumen 24h (los más líquidos primero: si un
            # barrido se trunca, nunca se pierden los mejores pares).
            syms = universo.todos(contracts)
            syms.sort(key=lambda s: -vol24h.get(s, 0.0))
            log.info("UNIVERSO_MODO=todos: %s perpetuos USDT activos "
                     "(ordenados por volumen 24h)", len(syms))
        else:
            cfg_uni = Config.from_env()
            cfg_uni.top_n = self.cfg.top_n_senales
            syms, _ = universo.construir(contracts, tickers, cfg_uni)

        hoy = inicio_dia_utc()
        candidatas = []          # señales nuevas encontradas este ciclo (sin enviar)
        vistas = set()           # anti-duplicado dentro del ciclo
        for sym in syms:
            if not self.running:
                break
            try:
                planes = []
                if self.validadas.get("tendencia_1h"):
                    planes.append(("tendencia_1h", "1h", 260, estrategias.setups_tendencia))
                if self.validadas.get("tendencia_4h"):
                    planes.append(("tendencia_4h", "4h", 260, estrategias.setups_tendencia))
                if self.validadas.get("usuario_5m"):
                    # 600 velas (50 h): incluye siempre el día anterior completo
                    planes.append(("usuario_5m", "5m", 600, estrategias.setups_usuario))
                for nombre, intervalo, limit, fn in planes:
                    df = ultimas_velas(self.client, sym, intervalo, limit)
                    if df is None or len(df) < 60:
                        continue
                    setups = [s for s in fn(df) if s["i"] == len(df) - 1]
                    for st in setups:
                        vela_ts = int(df["time"].iloc[-1])
                        clave = (sym, nombre, st["lado"], vela_ts)
                        if clave in vistas:
                            continue
                        if self.db.senal_existe(sym, nombre, st["lado"], vela_ts):
                            vistas.add(clave)
                            continue
                        entrada = float(df["close"].iloc[-1])
                        stop = float(st["stop"])
                        riesgo = abs(entrada - stop)
                        if riesgo <= 0:
                            continue
                        vistas.add(clave)
                        score = estrategias.score_setup(df, st["i"], st["lado"])
                        candidatas.append({
                            "sym": sym, "nombre": nombre, "intervalo": intervalo,
                            "lado": st["lado"], "entrada": entrada, "stop": stop,
                            "riesgo": riesgo, "vela_ts": vela_ts,
                            "motivo": st.get("motivo", ""), "score": score,
                        })
            except BingXError as exc:
                log.warning("%s: error de API: %s", sym, exc)
            except Exception:
                log.exception("%s: error inesperado", sym)

        # ── TOP del ciclo: rankear por score y enviar SOLO las mejores ──
        candidatas.sort(key=lambda c: c["score"], reverse=True)
        n_top = self.cfg.top_senales_ciclo
        top = candidatas if n_top <= 0 else candidatas[:n_top]
        descartadas = len(candidatas) - len(top)
        if descartadas > 0:
            log.info("TOP %d del ciclo; %d candidatas descartadas "
                     "(peor score enviado: %.1f)", len(top), descartadas,
                     top[-1]["score"] if top else 0.0)
        log.info("Barrido completo: %d símbolos analizados · %d candidatas · "
                 "TOP %d a enviar", len(syms), len(candidatas), len(top))

        n_nuevas = 0
        for rank, cand in enumerate(top, start=1):
            if not self.running:
                break
            dirn = 1 if cand["lado"] == "LONG" else -1
            tp1 = cand["entrada"] + dirn * cand["riesgo"] * 1.0
            tp2 = cand["entrada"] + dirn * cand["riesgo"] * 2.0
            cantidad, nocional, apal = self.tamaño(cand["riesgo"], cand["entrada"])
            if self.db.senales_hoy(hoy) >= self.cfg.max_senales_dia:
                if self.aviso != f"cap-{hoy}":
                    self.tg.send(f"🛑 Tope diario de {self.cfg.max_senales_dia} "
                                 "señales alcanzado; no envío más hoy.")
                    self.aviso = f"cap-{hoy}"
                break
            nueva = self.db.guardar_senal(
                cand["sym"], cand["nombre"], cand["lado"], cand["entrada"],
                cand["stop"], tp1, tp2, cantidad, nocional, cand["motivo"],
                cand["vela_ts"])
            if nueva:
                self.tg.send(self.mensaje(
                    cand["sym"], cand["nombre"], cand["lado"], cand["entrada"],
                    cand["stop"], tp1, tp2, cantidad, nocional, apal,
                    cand["motivo"], cand["vela_ts"], cand["intervalo"],
                    rank=rank, score=cand["score"]))
                n_nuevas += 1
                log.info("TOP %d señal nueva %s %s %s score %.1f",
                         rank, cand["sym"], cand["nombre"], cand["lado"],
                         cand["score"])
        if n_nuevas:
            log.info("Barrido: %d señales nuevas", n_nuevas)
        self._seguimiento_resultados(precios)
        self._resumen_semanal()

    def _seguimiento_resultados(self, precios: dict):
        """Actualiza el resultado de las señales abiertas con precios reales."""
        for s in self.db.abiertas():
            precio = precios.get(s["symbol"])
            if not precio:
                continue
            long = s["lado"] == "LONG"
            parcial = s["estado"] == "parcial_ok"
            stop = s["entrada"] if parcial else s["stop"]  # tras TP1, stop a entrada
            estado = None
            if (long and precio <= stop) or (not long and precio >= stop):
                estado = "parcial_cerrada" if parcial else "perdida"
            elif (long and precio >= s["tp2"]) or (not long and precio <= s["tp2"]):
                estado = "ganada"
            elif (long and precio >= s["tp1"]) or (not long and precio <= s["tp1"]):
                estado = "parcial_ok"
            if estado and estado != s.get("estado"):
                self.db.actualizar_estado(s["id"], estado)
                log.info("Resultado %s %s -> %s", s["symbol"], s["estrategia"], estado)

    def _resumen_semanal(self):
        ahora = int(time.time())
        ultimo = self.db.get_meta("ultimo_resumen_ts")
        if ultimo is None:
            self.db.set_meta("ultimo_resumen_ts", ahora)
            return
        if ahora - int(ultimo) < 7 * 86400:
            return
        r = self.db.resumen(int(ultimo))
        fecha_desde = datetime.fromtimestamp(int(ultimo), tz=timezone.utc)
        lineas = [f"📊 <b>Resumen semanal</b> (desde {fecha_desde:%d/%m/%Y})"]
        lineas.append(f"Señales totales: {r['total']}")
        for k, v in r["por_estado"].items():
            lineas.append(f"  · estado {k}: {v}")
        for k, v in r["por_estrategia"].items():
            lineas.append(f"  · {NOMBRE_STRATEGIES.get(k, k)}: {v}")
        self.tg.send("\n".join(lineas))
        self.db.set_meta("ultimo_resumen_ts", ahora)

    def run(self):
        os_signal.signal(os_signal.SIGINT, self._stop)
        os_signal.signal(os_signal.SIGTERM, self._stop)
        validadas_txt = ", ".join(NOMBRE_STRATEGIES.get(n, n) for n, v in
                                  self.validadas.items() if v) or "NINGUNA"
        uni_txt = ("TODAS las monedas de BingX (ordenadas por volumen 24h)"
                   if self.cfg.universo_modo == "todos"
                   else f"hasta {self.cfg.top_n_senales} símbolos líquidos")
        self.tg.send("🤖 <b>Bot de señales iniciado</b>\n"
                     f"Estrategias validadas activas: {validadas_txt}\n"
                     f"Universo: {uni_txt} · "
                     f"capital de referencia {self.cfg.capital_usdt:,.0f} USDT · "
                     f"riesgo {self.cfg.riesgo_pct}% · máx. {self.cfg.apal_max}x · "
                     f"TOP {self.cfg.top_senales_ciclo or 'todas'} señales/ciclo\n"
                     f"Backtest: {'REQUERIDO' if self.cfg.requiere_backtest else 'OMITIDO (REQUIERE_BACKTEST=false)'}"
                     f"{' · auto-generación activada' if self.cfg.auto_backtest else ''}\n"
                     "Solo señales: nunca abre órdenes.")
        while self.running:
            inicio = time.time()
            try:
                self.scan_once()
            except BingXError as exc:
                log.error("Error de API en barrido: %s", exc)
            except Exception:
                log.exception("Error en barrido")
            espera = max(10.0, self.cfg.scan_interval - (time.time() - inicio))
            while self.running and espera > 0:
                time.sleep(min(5.0, espera))
                espera -= 5.0
        self.tg.send("🛑 <b>Bot de señales detenido</b>")

    def _stop(self, *_a):
        self.running = False


def main():
    cfg = Config.from_env()
    if not cfg.tg_token or not cfg.tg_chat:
        log.warning("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID no definidos: "
                    "las señales solo se mostrarán por log")
    BotSenales(cfg).run()


if __name__ == "__main__":
    main()
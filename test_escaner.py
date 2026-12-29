"""Tests del escáner completo (cliente y Telegram falsos, sin red)."""
import json
import tempfile
import time
import unittest
from pathlib import Path

import pandas as pd

import estrategias
import main
from bingx_client import interval_ms
from config import Config


class FakeClient:
    """5 monedas en subida constante: cada vela 1h/4h es una ruptura."""

    def contracts(self):
        return [{"symbol": f"C{i}-USDT", "status": 1} for i in range(5)]

    def tickers(self):
        return [{"symbol": f"C{i}-USDT", "lastPrice": "100",
                 "quoteVolume": str(10_000_000 - i)} for i in range(5)]

    def klines(self, symbol, interval, limit=None):
        paso = interval_ms(interval)
        ultima = int(time.time() * 1000) // paso * paso - paso
        out = []
        for i in range(limit):
            p = 100 * 1.003 ** i
            out.append({"time": ultima - (limit - 1 - i) * paso, "open": p * 0.998,
                        "high": p * 1.001, "low": p * 0.997, "close": p, "volume": 10})
        return out


class FakeTG:
    def __init__(self):
        self.mensajes = []

    def send(self, texto):
        self.mensajes.append(texto)
        return True


class TestEscaner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=self.tmp.name, db_path=f"{self.tmp.name}/s.db",
                          requiere_backtest=False, max_senales_dia=4)

    def tearDown(self):
        self.tmp.cleanup()

    def bot(self):
        b = main.BotSenales(self.cfg)
        b.client, b.tg = FakeClient(), FakeTG()
        self.addCleanup(b.db.cerrar)
        return b

    def test_barrido_envia_y_respeta_tope_diario(self):
        b = self.bot()
        b.scan_once()
        self.assertEqual(sum("SEÑAL" in m for m in b.tg.mensajes), 3)
        b.scan_once()
        b.scan_once()
        self.assertEqual(sum("SEÑAL" in m for m in b.tg.mensajes), 4)
        self.assertEqual(sum("Tope diario" in m for m in b.tg.mensajes), 1)

    def test_tras_tp1_el_stop_es_la_entrada(self):
        b = self.bot()
        b.db.guardar_senal("X-USDT", "tendencia_1h", "LONG", 100, 90, 110, 120,
                           1, 100, "t", 1)
        b._seguimiento_resultados({"X-USDT": 111})
        b._seguimiento_resultados({"X-USDT": 99})
        estado = b.db.con.execute("SELECT estado FROM senales").fetchone()[0]
        self.assertEqual(estado, "parcial_cerrada")

    def test_informe_antiguo_se_ignora(self):
        ruta = Path(self.tmp.name) / "informe_backtest.json"
        ruta.write_text(json.dumps({"estrategias": {"usuario_5m": {"pasa": True}}}))
        self.assertEqual(self.bot().informe, {})


class TestFailedBreakout(unittest.TestCase):
    def detectar(self, vela):
        n = 600
        t0 = 1_798_329_600_000
        df = pd.DataFrame({"time": [t0 + i * 300_000 for i in range(n)], "open": 100.0,
                           "high": 101.0, "low": 99.0, "close": 100.0, "volume": 10.0})
        df.loc[n - 1, ["open", "high", "low", "close", "volume"]] = vela
        return [s["lado"] for s in estrategias.setups_usuario(df)
                if s["i"] == n - 1 and "Failed" in s["motivo"]]

    def test_long(self):
        self.assertEqual(self.detectar([99.2, 100.6, 97.0, 100.5, 50.0]), ["LONG"])

    def test_short(self):
        self.assertEqual(self.detectar([100.8, 103.0, 99.4, 99.5, 50.0]), ["SHORT"])


if __name__ == "__main__":
    unittest.main()

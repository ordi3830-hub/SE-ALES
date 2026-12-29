"""Tests de descarga/almacenamiento de velas (con cliente falso, sin red)."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import velas
from bingx_client import interval_ms
from config import Config


def velas_sinteticas(n, step_ms, end_ms):
    out = []
    t = end_ms - (n - 1) * step_ms
    precio = 100.0
    for i in range(n):
        out.append({"time": t + i * step_ms, "open": str(precio),
                    "high": str(precio + 1), "low": str(precio - 1),
                    "close": str(precio + 0.5), "volume": "10"})
    return out


class FakeClient:
    def __init__(self, klines):
        self.kl = klines
        self.llamadas = 0

    def klines_rango(self, symbol, interval, start_ms, end_ms, paso=1440):
        self.llamadas += 1
        return self.kl


class TestVelas(unittest.TestCase):
    def test_normalizar_ordena_y_deduplica(self):
        step = interval_ms("1h")
        now = int(time.time() * 1000)
        ks = velas_sinteticas(5, step, now - step)
        desordenado = [ks[2], ks[0], ks[4], ks[1], ks[3], ks[2]]  # con duplicado
        df = velas.normalizar(desordenado)
        self.assertEqual(len(df), 5)
        self.assertTrue(df["time"].is_monotonic_increasing)

    def test_quita_vela_en_formacion(self):
        step = interval_ms("1h")
        now = int(time.time() * 1000)
        ks = velas_sinteticas(10, step, now)   # la última abre ahora: en formación
        df = velas.normalizar(ks)
        df2 = velas.quitar_vela_en_formacion(df, "1h")
        self.assertEqual(len(df2), 9)

    def test_descargar_y_guardar_roundtrip(self):
        step = interval_ms("1h")
        now = int(time.time() * 1000)
        ks = velas_sinteticas(50, step, now - step)   # todas cerradas
        fake = FakeClient(ks)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config()
            cfg.data_dir = tmp
            stats = velas.descargar_y_guardar(fake, cfg, "TEST-USDT", "1h", meses=1)
            self.assertEqual(stats["velas"], 50)
            df = velas.cargar(cfg, "TEST-USDT", "1h")
            self.assertIsNotNone(df)
            self.assertEqual(len(df), 50)
            self.assertIn("TEST-USDT_1h", velas.listado(cfg))

    def test_cargar_inexistente_devuelve_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config()
            cfg.data_dir = tmp
            self.assertIsNone(velas.cargar(cfg, "NOPE-USDT", "1h"))


if __name__ == "__main__":
    unittest.main()
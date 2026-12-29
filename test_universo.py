"""Tests del filtro de universo líquido (datos sintéticos)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import universo
from config import Config

CONTRACTS = [
    {"symbol": "BTC-USDT", "status": 1},
    {"symbol": "ETH-USDT", "status": 1},
    {"symbol": "OLD-USDT", "status": 0},          # contrato inactivo
    {"symbol": "XYZ-BTC", "status": 1},           # no es -USDT
    {"symbol": "LOWQS-USDT", "status": 1},
    {"symbol": "SINBID-USDT", "status": 1},
]
TICKERS = [
    {"symbol": "BTC-USDT", "quoteVolume": "10000000", "bidPrice": "100",
     "askPrice": "100.02", "lastPrice": "100"},
    {"symbol": "ETH-USDT", "quoteVolume": "500000", "bidPrice": "10",
     "askPrice": "10.01", "lastPrice": "10"},     # volumen bajo
    {"symbol": "LOWQS-USDT", "quoteVolume": "9000000", "bidPrice": "1",
     "askPrice": "1.05", "lastPrice": "1"},       # spread 5%
    {"symbol": "SINBID-USDT", "quoteVolume": "8000000", "lastPrice": "5"},
    {"symbol": "OLD-USDT", "quoteVolume": "99000000", "bidPrice": "1",
     "askPrice": "1.0001", "lastPrice": "1"},
]


class TestUniverso(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()
        self.cfg.min_quote_volume = 1_000_000
        self.cfg.max_spread_pct = 0.10
        self.cfg.top_n = 0

    def test_filtros(self):
        syms, _ = universo.construir(CONTRACTS, TICKERS, self.cfg)
        self.assertIn("BTC-USDT", syms)        # volumen OK, spread 0.02% OK
        self.assertIn("SINBID-USDT", syms)     # sin bid/ask: spread desconocido, se conserva
        self.assertNotIn("ETH-USDT", syms)     # volumen < mínimo
        self.assertNotIn("LOWQS-USDT", syms)   # spread 5% > 0.10%
        self.assertNotIn("OLD-USDT", syms)     # contrato inactivo
        self.assertNotIn("XYZ-BTC", syms)      # no es par USDT

    def test_top_n(self):
        self.cfg.top_n = 1
        syms, _ = universo.construir(CONTRACTS, TICKERS, self.cfg)
        self.assertEqual(len(syms), 1)
        self.assertEqual(syms[0], "BTC-USDT")  # el de mayor volumen aprobado

    def test_informe_ordenado_por_volumen(self):
        _, df = universo.construir(CONTRACTS, TICKERS, self.cfg)
        diffs = df["quote_volume_24h"].diff().dropna()
        self.assertTrue((diffs <= 0).all())

    def test_todos_sin_filtros(self):
        # Modo "todos": solo exige -USDT y contrato activo (sin volumen/spread)
        syms = universo.todos(CONTRACTS)
        self.assertIn("BTC-USDT", syms)
        self.assertIn("LOWQS-USDT", syms)    # spread alto: incluido en modo "todos"
        self.assertIn("SINBID-USDT", syms)
        self.assertNotIn("OLD-USDT", syms)   # contrato inactivo
        self.assertNotIn("XYZ-BTC", syms)    # no es par USDT
        self.assertEqual(len(syms), len(set(syms)))  # sin duplicados


if __name__ == "__main__":
    unittest.main()
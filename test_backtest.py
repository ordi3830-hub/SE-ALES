"""Tests del motor de backtest (datos sintéticos, sin red).

Verifican las reglas del usuario:
  - Entrada en la apertura de la vela siguiente.
  - Stop y objetivo en la misma vela -> cuenta como STOP.
  - Las comisiones y el deslizamiento reducen el R.
  - Parcial en TP1 (50%) y resto en TP2.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from backtest import backtestear, metricas, partir_70_30

T0 = 1_700_000_000_000
PASO = 3_600_000  # 1h


def df_desde(filas):
    """filas: lista de (open, high, low, close)."""
    n = len(filas)
    return pd.DataFrame({
        "time": [T0 + i * PASO for i in range(n)],
        "open": [f[0] for f in filas],
        "high": [f[1] for f in filas],
        "low": [f[2] for f in filas],
        "close": [f[3] for f in filas],
        "volume": [1.0] * n,
    })


class TestBacktest(unittest.TestCase):
    def test_entrada_en_apertura_siguiente(self):
        # Setup en vela 0 (cierre 100, stop 90). Entrada debe ser open de vela 1 = 100.
        df = df_desde([(100, 101, 99, 100),     # vela 0: setup
                       (100, 105, 99, 104),     # vela 1: entrada; sin tocar nada
                       (104, 125, 103, 124)])   # vela 2: TP1 y TP2
        setups = [{"i": 0, "lado": "LONG", "stop": 90, "motivo": "test"}]
        trades = backtestear(df, setups, fee=0.0, slip=0.0, funding_8h=0.0)
        # Entrada 100, riesgo 10, tp1 110, tp2 120: parcial + TP2
        self.assertEqual(len(trades), 2)
        self.assertAlmostEqual(trades[0]["r"], 1.0, places=6)   # TP1 a +1R
        self.assertAlmostEqual(trades[0]["frac"], 0.5, places=6)
        self.assertAlmostEqual(trades[1]["r"], 2.0, places=6)   # TP2 a +2R
        m = metricas(trades)
        self.assertEqual(m["ops"], 1)
        self.assertAlmostEqual(m["total_r"], 1.5, places=6)     # 0.5*1 + 0.5*2

    def test_stop_y_objetivo_misma_vela_cuenta_como_stop(self):
        # Vela 1: low toca el stop (90) y high toca el TP1 (110) -> regla: STOP.
        df = df_desde([(100, 101, 99, 100),
                       (100, 110, 85, 90)])
        setups = [{"i": 0, "lado": "LONG", "stop": 90, "motivo": "test"}]
        trades = backtestear(df, setups, fee=0.0, slip=0.0, funding_8h=0.0)
        self.assertEqual(len(trades), 1)
        self.assertIn("STOP", trades[0]["motivo"])
        self.assertAlmostEqual(trades[0]["r"], -1.0, places=6)  # -(100-90)/10

    def test_costes_reducen_el_r(self):
        df = df_desde([(100, 101, 99, 100),
                       (100, 101, 85, 90)])   # stop puro
        setups = [{"i": 0, "lado": "LONG", "stop": 90, "motivo": "test"}]
        sin_costes = backtestear(df, setups, fee=0.0, slip=0.0, funding_8h=0.0)
        con_costes = backtestear(df, setups, fee=0.0005, slip=0.0002, funding_8h=0.0)
        self.assertAlmostEqual(sin_costes[0]["r"], -1.0, places=6)
        self.assertLess(con_costes[0]["r"], sin_costes[0]["r"])

    def test_funding_acumula(self):
        # Posición abierta muchas velas: el funding debe restar R.
        filas = [(100, 101, 99, 100)] + [(100, 101, 99, 100)] * 100
        df = df_desde(filas)
        setups = [{"i": 0, "lado": "LONG", "stop": 90, "motivo": "test"}]
        trades = backtestear(df, setups, fee=0.0, slip=0.0, funding_8h=0.001)
        self.assertEqual(len(trades), 1)
        self.assertIn("FIN", trades[0]["motivo"])
        self.assertLess(trades[0]["r"], 0.0)  # 100h ≈ 12.5 funding de 0.1% > ganancia 0

    def test_split_70_30(self):
        trades = [{"op_id": 1, "hora": T0, "r": 1.0, "frac": 1.0, "motivo": "", "lado": "LONG"},
                  {"op_id": 2, "hora": T0 + int(0.8 * 10 * PASO), "r": -1.0, "frac": 1.0,
                   "motivo": "", "lado": "LONG"}]
        tune, valid = partir_70_30(trades, T0, T0 + 10 * PASO)
        self.assertEqual(len(tune), 1)
        self.assertEqual(len(valid), 1)


if __name__ == "__main__":
    unittest.main()
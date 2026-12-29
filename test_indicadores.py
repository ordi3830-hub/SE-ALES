"""Tests de indicadores con valores conocidos."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd

from indicadores import atr, highest, lowest, roc, sma


class TestIndicadores(unittest.TestCase):
    def test_sma(self):
        s = pd.Series([1, 2, 3, 4], dtype=float)
        out = sma(s, 2)
        self.assertTrue(np.isnan(out.iloc[0]))
        self.assertAlmostEqual(float(out.iloc[1]), 1.5)
        self.assertAlmostEqual(float(out.iloc[3]), 3.5)

    def test_highest_y_lowest(self):
        s = pd.Series([3, 1, 2, 5], dtype=float)
        self.assertEqual(float(highest(s, 2).iloc[2]), 2.0)
        self.assertEqual(float(lowest(s, 2).iloc[1]), 1.0)

    def test_atr_constante(self):
        n = 40
        df = pd.DataFrame({
            "high": [101.0] * n, "low": [99.0] * n,
            "close": [100.0] * n, "open": [100.0] * n,
            "volume": [1.0] * n,
        })
        a = atr(df, 14)
        # TR constante = 2 -> el ATR (Wilder) converge a 2
        self.assertAlmostEqual(float(a.iloc[-1]), 2.0, places=6)

    def test_roc(self):
        s = pd.Series([100, 110, 121], dtype=float)
        out = roc(s, 1)
        self.assertAlmostEqual(float(out.iloc[2]), 10.0, places=6)


if __name__ == "__main__":
    unittest.main()
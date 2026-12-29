"""Tests del ranking de señales (score_setup) y del RSI."""
import unittest

import numpy as np
import pandas as pd

import indicadores
import estrategias


def df_serie(n=250, drift=0.001, vol_base=1000.0, seed=3, cierre_alto=False):
    """DataFrame OHLCV sintético con tendencia y volumen."""
    rng = np.random.default_rng(seed)
    px = 100.0
    rows = []
    for i in range(n):
        px *= 1 + drift + rng.normal(0, 0.001)
        o = px * 0.999
        c = px
        hi = px * (1.004 if cierre_alto else 1.002)
        lo = px * 0.998
        v = vol_base * (1 + rng.random() * 0.2)
        rows.append({"time": i * 60000, "open": o, "high": hi, "low": lo,
                     "close": c, "volume": v})
    return pd.DataFrame(rows)


class TestRsi(unittest.TestCase):
    def test_rsi_extremos(self):
        # Subida continua -> RSI alto; bajada continua -> RSI bajo
        up = pd.Series(np.linspace(100, 200, 60))
        down = pd.Series(np.linspace(200, 100, 60))
        r_up = indicadores.rsi(up).iloc[-1]
        r_down = indicadores.rsi(down).iloc[-1]
        self.assertGreater(r_up, 70)
        self.assertLess(r_down, 30)

    def test_rsi_nan_inicio(self):
        s = pd.Series(np.linspace(100, 110, 20))
        r = indicadores.rsi(s)
        self.assertTrue(np.isnan(r.iloc[0]))


class TestScoreSetup(unittest.TestCase):
    def test_rango(self):
        df = df_serie()
        s = estrategias.score_setup(df, len(df) - 1, "LONG")
        self.assertGreaterEqual(s, 0.0)
        self.assertLessEqual(s, 100.0)

    def test_fuerte_vs_debil(self):
        # Fuerte: tendencia alcista, volumen spike, cierre en el máximo
        df_f = df_serie(drift=0.004, seed=7)
        spike = df_f["volume"].iloc[:-1].mean() * 2.5
        df_f.loc[df_f.index[-1], "volume"] = spike
        df_f.loc[df_f.index[-1], "close"] = df_f.loc[df_f.index[-1], "high"]
        # Débil: tendencia bajista, volumen plano, cierre en el mínimo
        df_d = df_serie(drift=-0.004, seed=7)
        df_d.loc[df_d.index[-1], "close"] = df_d.loc[df_d.index[-1], "low"]

        s_f = estrategias.score_setup(df_f, len(df_f) - 1, "LONG")
        s_d = estrategias.score_setup(df_d, len(df_d) - 1, "LONG")
        self.assertGreater(s_f, s_d)

    def test_datos_insuficientes(self):
        df = df_serie(n=30)
        self.assertEqual(estrategias.score_setup(df, 29, "LONG"), 0.0)
        df2 = df_serie()
        self.assertEqual(estrategias.score_setup(df2, 9999, "LONG"), 0.0)

    def test_top3_seleccion(self):
        """Simula el ranking del ciclo: 5 candidatas -> solo 3 mejores."""
        cands = [{"sym": f"S{i}", "score": 90 - i * 10} for i in range(5)]
        cands.sort(key=lambda c: c["score"], reverse=True)
        top = cands[:3]  # TOP_SENALES_CICLO = 3
        self.assertEqual(len(top), 3)
        self.assertEqual([c["sym"] for c in top], ["S0", "S1", "S2"])
        self.assertEqual(len(cands) - len(top), 2)  # descartadas


if __name__ == "__main__":
    unittest.main()
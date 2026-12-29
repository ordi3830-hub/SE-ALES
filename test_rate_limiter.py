"""Tests del rate limiter (sin esperas reales: reloj y sleep inyectados)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bingx_client import RateLimiter


class RelojFalso:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class DurmFalso:
    def __init__(self, reloj):
        self.reloj = reloj
        self.duerme = []

    def __call__(self, segundos):
        self.duerme.append(segundos)
        self.reloj.t += segundos


class TestRateLimiter(unittest.TestCase):
    def test_rafaga_inicial(self):
        reloj = RelojFalso()
        dormir = DurmFalso(reloj)
        rl = RateLimiter(10.0, 3, clock=reloj, sleep=dormir)
        rl.adquirir()
        rl.adquirir()
        rl.adquirir()
        self.assertEqual(dormir.duerme, [])       # los 3 primeros: immediatos
        rl.adquirir()                             # 4º: bucket vacío -> 0.1 s
        self.assertEqual(len(dormir.duerme), 1)
        self.assertAlmostEqual(dormir.duerme[0], 0.1, places=6)

    def test_reposicion_de_tokens(self):
        reloj = RelojFalso()
        dormir = DurmFalso(reloj)
        rl = RateLimiter(10.0, 1, clock=reloj, sleep=dormir)
        rl.adquirir()
        reloj.t += 1.0                            # 1 s repone (tope capacidad 1)
        rl.adquirir()
        self.assertEqual(dormir.duerme, [])       # sin espera

    def test_tasa_sostenida(self):
        reloj = RelojFalso()
        dormir = DurmFalso(reloj)
        rl = RateLimiter(2.0, 1, clock=reloj, sleep=dormir)
        rl.adquirir()
        rl.adquirir()                             # +0.5 s
        rl.adquirir()                             # +0.5 s
        self.assertAlmostEqual(sum(dormir.duerme), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
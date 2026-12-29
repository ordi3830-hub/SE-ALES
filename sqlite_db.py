"""SQLite: cada señal y su resultado (fase 3). Pensado para volumen Railway."""
import sqlite3
import time
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS senales (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  estrategia TEXT NOT NULL,
  lado TEXT NOT NULL,
  entrada REAL, stop REAL, tp1 REAL, tp2 REAL,
  cantidad REAL, nocional REAL,
  motivo TEXT,
  vela_ts INTEGER NOT NULL,
  creada_ts INTEGER NOT NULL,
  estado TEXT DEFAULT 'abierta',
  actualizada_ts INTEGER,
  UNIQUE(symbol, estrategia, lado, vela_ts)
);
CREATE TABLE IF NOT EXISTS meta (clave TEXT PRIMARY KEY, valor TEXT);
CREATE INDEX IF NOT EXISTS idx_estado ON senales(estado);
CREATE INDEX IF NOT EXISTS idx_creada ON senales(creada_ts);
"""


class DB:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(path)
        self.con.executescript(ESQUEMA)
        self.con.commit()

    def senal_existe(self, symbol, estrategia, lado, vela_ts) -> bool:
        cur = self.con.execute(
            "SELECT 1 FROM senales WHERE symbol=? AND estrategia=? AND lado=? AND vela_ts=?",
            (symbol, estrategia, lado, vela_ts))
        return cur.fetchone() is not None

    def guardar_senal(self, symbol, estrategia, lado, entrada, stop, tp1, tp2,
                      cantidad, nocional, motivo, vela_ts) -> bool:
        """Devuelve True si es nueva (False si ya existía: anti-repetidas)."""
        try:
            self.con.execute(
                """INSERT INTO senales (symbol, estrategia, lado, entrada, stop, tp1, tp2,
                   cantidad, nocional, motivo, vela_ts, creada_ts, estado)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'abierta')""",
                (symbol, estrategia, lado, entrada, stop, tp1, tp2,
                 cantidad, nocional, motivo, vela_ts, int(time.time())))
            self.con.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def senales_hoy(self, dia_inicio_ts: int) -> int:
        cur = self.con.execute("SELECT COUNT(*) FROM senales WHERE creada_ts>=?",
                               (dia_inicio_ts,))
        return int(cur.fetchone()[0])

    def abiertas(self):
        cur = self.con.execute(
            """SELECT id, symbol, estrategia, lado, entrada, stop, tp1, tp2, estado
               FROM senales WHERE estado IN ('abierta','parcial_ok')""")
        cols = ["id", "symbol", "estrategia", "lado", "entrada", "stop", "tp1", "tp2", "estado"]
        return [dict(zip(cols, fila)) for fila in cur.fetchall()]

    def actualizar_estado(self, id_, estado):
        self.con.execute("UPDATE senales SET estado=?, actualizada_ts=? WHERE id=?",
                         (estado, int(time.time()), id_))
        self.con.commit()

    def resumen(self, desde_ts: int) -> dict:
        cur = self.con.execute(
            """SELECT estado, COUNT(*) FROM senales WHERE creada_ts>=? GROUP BY estado""",
            (desde_ts,))
        por_estado = dict(cur.fetchall())
        cur = self.con.execute(
            """SELECT estrategia, COUNT(*) FROM senales WHERE creada_ts>=? GROUP BY estrategia""",
            (desde_ts,))
        por_estrategia = dict(cur.fetchall())
        return {"total": sum(por_estado.values()), "por_estado": por_estado,
                "por_estrategia": por_estrategia}

    def get_meta(self, clave, default=None):
        cur = self.con.execute("SELECT valor FROM meta WHERE clave=?", (clave,))
        fila = cur.fetchone()
        return fila[0] if fila else default

    def set_meta(self, clave, valor):
        self.con.execute("INSERT OR REPLACE INTO meta (clave, valor) VALUES (?,?)",
                         (clave, str(valor)))
        self.con.commit()

    def cerrar(self):
        self.con.close()
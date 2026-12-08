"""Bitácora SQLite local, separada del libro de operaciones de Freqtrade."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3


class Memory:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True,exist_ok=True)
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS registro (
                categoria TEXT NOT NULL, clave TEXT NOT NULL, momento TEXT NOT NULL,
                mercado TEXT, motivo TEXT NOT NULL, datos TEXT NOT NULL,
                PRIMARY KEY(categoria, clave))''')
            db.execute('CREATE INDEX IF NOT EXISTS registro_tiempo ON registro(momento)')

    def connect(self):
        db = sqlite3.connect(self.path,timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def record(self, category, key, time, pair, reason, details=None):
        values = (category,str(key),time.isoformat(),pair,reason,
                  json.dumps(details or {},allow_nan=False,ensure_ascii=False,sort_keys=True))
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO registro VALUES (?,?,?,?,?,?)',values)

    def recent(self, limit=10):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                'SELECT * FROM registro ORDER BY momento DESC, rowid DESC LIMIT ?',(limit,))]

    def counts(self):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute(
                'SELECT categoria,motivo,count(*) AS total FROM registro GROUP BY categoria,motivo')]

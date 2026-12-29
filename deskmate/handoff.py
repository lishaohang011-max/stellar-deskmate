"""Durable handoff fences. Stores linkage and identity hashes, never transcripts."""
import json
from pathlib import Path
import sqlite3
from contextlib import contextmanager


class HandoffStore:
    def __init__(self,path=None):
        self.path=Path(path) if path else None
        self.memory={}
        if self.path:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with self.connection() as db:
                db.execute('CREATE TABLE IF NOT EXISTS handoffs (source TEXT PRIMARY KEY, record TEXT NOT NULL)')

    @contextmanager
    def connection(self):
        db=sqlite3.connect(self.path)
        try:
            with db:yield db
        finally:db.close()

    def get(self,source):
        if not self.path:return self.memory.get(source)
        with self.connection() as db:
            row=db.execute('SELECT record FROM handoffs WHERE source=?',(source,)).fetchone()
        return json.loads(row[0]) if row else None

    def reserve(self,source,record):
        if not self.path:
            if source in self.memory:return False
            self.memory[source]=dict(record);return True
        with self.connection() as db:
            cursor=db.execute('INSERT OR IGNORE INTO handoffs VALUES (?,?)',(source,json.dumps(record)))
            return cursor.rowcount==1

    def complete(self,source,record):
        if not self.path:self.memory[source]=dict(record);return
        with self.connection() as db:
            db.execute('UPDATE handoffs SET record=? WHERE source=?',(json.dumps(record),source))

"""Apply a one-time, reversible B sidebar cleanup on cold start."""
import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from .config import Settings
from . import pair_view as pv

def apply(settings):
    marker=settings.source_path.parent/'focus-B-once.txt'
    if not marker.exists():
        return
    ident=marker.read_text(encoding='utf-8-sig').strip()
    home=Path(settings.profiles['B']['home'])
    with closing(pv.m.readonly(home/pv.m.STATE)) as state:
        if not state.execute('SELECT 1 FROM threads WHERE id=? AND archived=0',(ident,)).fetchone():
            return
    with closing(sqlite3.connect((home/pv.m.DESK).as_uri()+'?mode=rw',uri=True)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        scope,data=pv.read(db)
        sections=pv.custom(data) or {}
        current='codex:thread:local:'+ident
        if not scope or not any(group.get('itemKeys')==[current] and
                group.get('id') not in sections.get('collapsedSectionIds',[])
                for group in sections.get('sections',[])):
            return
        backup=settings.state_dir/'metadata-backups'
        backup.mkdir(exist_ok=True,parents=True)
        before=data.get(pv.COLLAPSED,{})
        (backup/f'B-focus-{time.time_ns()}.json').write_text(json.dumps(before),encoding='utf8')
        after=dict(before,chats=True,threads=True,cloud=True,pinned=True)
        db.execute('INSERT INTO settings(scope,key,value) VALUES(?,?,?) ON CONFLICT(scope,key) DO UPDATE SET value=excluded.value',
                   (scope,pv.COLLAPSED,json.dumps(after)))
        if pv.read(db)[1][pv.COLLAPSED]!=after:
            raise ValueError('B sidebar check failed')
    marker.rename(marker.with_name(f'focus-B-applied-{time.time_ns()}.txt'))

if __name__=='__main__':
    apply(Settings.load(sys.argv[1]))

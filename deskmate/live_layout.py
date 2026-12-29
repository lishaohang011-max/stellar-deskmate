"""Watch committed catalog metadata. Never copy rollouts, credentials or project files."""
import asyncio
import ctypes
import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from . import desktop_projects as desktop
from . import sidebar

STATE = 'state_5.sqlite'
DESK = '.codex-global-state.sqlite'
TURNS = 'thread_history_1.sqlite'
ORDER = 'sidebar-project-thread-orders'


def digest(value):
    return hashlib.blake2b(json.dumps(value, sort_keys=True, ensure_ascii=False).encode(),
                           digest_size=16).hexdigest()


def readonly(path):
    return sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=.4)


def setting(db, key):
    row=db.execute("SELECT value FROM settings WHERE scope='global' AND key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else {}


class Changes:
    """Use Windows folder notifications as hints; data_version catches in-place WAL writes."""
    def __init__(self, homes):
        self.homes=homes
        self.connections={}
        self.versions={}
        self.handles=[]
        if os.name=='nt':
            from ctypes import wintypes as w
            api=self.api=ctypes.WinDLL('kernel32',use_last_error=True)
            first=api.FindFirstChangeNotificationW
            first.argtypes=[w.LPCWSTR,w.BOOL,w.DWORD]
            first.restype=w.HANDLE
            api.WaitForMultipleObjects.argtypes=[w.DWORD,ctypes.POINTER(w.HANDLE),w.BOOL,w.DWORD]
            api.FindNextChangeNotification.argtypes=[w.HANDLE]
            api.FindCloseChangeNotification.argtypes=[w.HANDLE]
            for path in homes.values():
                handle=first(str(path),False,0x19)
                if handle and handle!=ctypes.c_void_p(-1).value:
                    self.handles.append(handle)

    def _wait(self):
        if not self.handles:
            time.sleep(.65)
            return
        n=len(self.handles)
        handles=(ctypes.c_void_p*n)(*self.handles)
        index=self.api.WaitForMultipleObjects(n,handles,False,1500)
        if 0<=index<n:
            self.api.FindNextChangeNotification(self.handles[index])
        elif index<0:
            time.sleep(.65)

    async def wait(self):
        # Shield the native wait so no handle closes under WaitForMultipleObjects.
        task=asyncio.create_task(asyncio.to_thread(self._wait))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await task
            raise
        await asyncio.sleep(.25)

    def changed(self):
        changed=set()
        for name,home in self.homes.items():
            for filename in (STATE,DESK,TURNS):
                path=Path(home)/filename
                key=(name,filename)
                try:
                    stamp=path.stat().st_ino
                except FileNotFoundError:
                    stamp=None
                old=self.versions.get(key)
                if old and old[0]!=stamp and key in self.connections:
                    self.connections.pop(key).close()
                if stamp is None:
                    version=None
                else:
                    if key not in self.connections:
                        self.connections[key]=readonly(path)
                        self.connections[key].execute('PRAGMA cache_size=-256')
                    version=self.connections[key].execute('PRAGMA data_version').fetchone()[0]
                if old!=(stamp,version):
                    changed.add(key)
                    self.versions[key]=(stamp,version)
        return changed

    def close(self):
        for db in self.connections.values():
            db.close()
        for handle in self.handles:
            self.api.FindCloseChangeNotification(handle)
        self.handles.clear()
        self.connections.clear()


def chat_stamp(home):
    with closing(readonly(Path(home)/STATE)) as db:
        rows=db.execute('SELECT id, updated_at_ms, archived, project_id, title FROM threads ORDER BY id')
        h=hashlib.blake2b(digest_size=16)
        for row in rows:
            h.update(repr(row).encode())
    with closing(readonly(Path(home)/DESK)) as db:
        h.update(digest(setting(db,'thread-project-assignments')).encode())
    return h.digest()


def layout(home):
    with closing(readonly(Path(home)/STATE)) as db:
        native=list(db.execute('SELECT id,name,position FROM projects ORDER BY position,id'))
        roots=list(db.execute('SELECT project_id,path,position FROM project_roots ORDER BY project_id,position'))
    with closing(readonly(Path(home)/DESK)) as db:
        view=desktop.read_keys(db)
        orders=setting(db,ORDER)
    from . import pair_view
    return (digest([native,roots]),digest(desktop.rows(view)),digest(orders),digest(pair_view.state(home)))


def alias(viewer,source,project,ident):
    return str(uuid.uuid5(uuid.NAMESPACE_URL,f'stellar/{viewer}/{source}/{project}/{ident}'))


def info(home):
    with closing(readonly(Path(home)/DESK)) as db:
        state=desktop.read_keys(db)
        orders=setting(db,ORDER)
        assigned=setting(db,'thread-project-assignments')
    host='local:'+str(home)
    ids=next((v for k,v in state.get(desktop.KEYS[2],{}).items()
              if k.casefold()==host.casefold()),{})
    with closing(readonly(Path(home)/STATE)) as db:
        threads=dict(db.execute('SELECT id,project_id FROM threads WHERE archived=0'))
    for ident,entry in assigned.items():
        if ident in threads and isinstance(entry,dict):
            p=entry.get('projectId')
            threads[ident]=ids.get(p,p) if entry.get('projectKind')=='local' else None
    return desktop.rows(state),ids,orders,threads


def translated(source, target, src, dst):
    from copy import deepcopy
    result=deepcopy(dst[2])
    for row in src[0]:
        matches=[r for r in dst[0] if sidebar.key(r)==sidebar.key(row)]
        if len(matches)!=1 or sum(sidebar.key(r)==sidebar.key(row) for r in src[0])!=1:
            continue
        left,right=row['id'],matches[0]['id']
        a,b=src[1].get(left),dst[1].get(right)
        if not a or not b:
            continue
        mapping={i:alias(target,source,b,i) for i,p in src[3].items() if p==a}
        mapping.update({alias(source,target,a,i):i for i,p in dst[3].items() if p==b})
        if left not in src[2]:
            continue
        seq=src[2][left].get('threadIds',[])
        old=result.get(right,{}).get('threadIds',[])
        ordered=list(dict.fromkeys(mapping[i] for i in seq if i in mapping))
        if ordered:
            seen=set(ordered)
            result[right]={**result.get(right,{}),'threadIds':ordered+[i for i in old if i not in seen]}
    return result


def mirror_orders(settings, source):
    target='B' if source=='A' else 'A'
    homes={k:Path(settings.profiles[k]['home']) for k in (source,target)}
    src,dst=info(homes[source]),info(homes[target])
    after=translated(source,target,src,dst)
    if after==dst[2]:
        return 0
    backups=settings.state_dir/'metadata-backups'
    backups.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect((homes[target]/DESK).as_uri()+'?mode=rw',uri=True,timeout=1)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if setting(db,ORDER)!=dst[2] or desktop.rows(desktop.read_keys(db))!=dst[0]:
            raise ValueError('侧栏已变化，取消本次排序')
        with closing(readonly(homes[source]/DESK)) as origin:
            if setting(origin,ORDER)!=src[2]:
                raise ValueError('来源顺序已改变')
        with (backups/f'order-{target}-{time.time_ns()}.json').open('x',encoding='utf8') as f:
            json.dump(dst[2],f)
        db.execute("INSERT INTO settings(scope,key,value) VALUES('global',?,?) "
                   "ON CONFLICT(scope,key) DO UPDATE SET value=excluded.value",(ORDER,json.dumps(after)))
        if setting(db,ORDER)!=after:
            raise ValueError('排列复核失败')
    return sum(dst[2].get(k)!=v for k,v in after.items())


def reconcile(settings, before):
    """One writer across both launchers. Skip conflicting simultaneous edits."""
    with sidebar.exclusive(settings.state_dir):
        homes={k:settings.profiles[k]['home'] for k in 'AB'}
        removed=settings.source_path.parent/'manager-removed.json'
        if removed.exists() and set(json.loads(removed.read_text(encoding='utf-8-sig'))) & set(homes):
            return before
        now={k:layout(v) for k,v in homes.items()}
        changed=[n for n in homes if now[n][:2]!=before[n][:2]]
        orders=[n for n in homes if now[n][2]!=before[n][2]]
        if len(changed)==1:
            leader='B'
            desk=changed==['B'] and now[leader][0]==before[leader][0]
            pair=replace(settings,profiles={k:settings.profiles[k] for k in homes})
            asyncio.run(asyncio.wait_for(sidebar.sync(pair,True,leader,desk),30))
        display=[n for n in homes if now[n][3]!=before[n][3]]
        if display:
            from . import pair_view
            pair_view.align(settings,'B')
        if orders:
            mirror_orders(settings,'B')
        return {k:layout(v) for k,v in homes.items()}

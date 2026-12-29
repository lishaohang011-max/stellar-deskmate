"""Desktop project-only metadata. Preserve local IDs and unrelated settings."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time
import uuid

from .project_metadata import KEYS


def load(home):
    path = Path(home)/'.codex-global-state.sqlite'
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        return read_keys(db)


def read_keys(db):
    raw = dict(db.execute("SELECT key,value FROM settings WHERE scope='global' "
                          "AND key IN (?,?,?)",KEYS))
    return {k:json.loads(v) for k,v in raw.items()}


def rows(state):
    projects = state.get(KEYS[0],{})
    order = dict.fromkeys([*state.get(KEYS[1],[]),*projects])
    return [{'id':i,'name':projects[i]['name'],
             'roots':[{'path':p} for p in projects[i]['rootPaths']]}
            for i in order if i in projects]


def project_view(home, original, native):
    from .sidebar import key
    import copy
    result = copy.deepcopy(original)
    local = result.setdefault(KEYS[0],{})
    hosts = result.setdefault(KEYS[2],{})
    host = 'local:'+str(home)
    host = next((h for h in hosts if h.casefold()==host.casefold()),host)
    mapping = hosts.setdefault(host,{})
    old = rows(original)
    unused = {r['id']:r for r in old}
    assigned = {}
    # Exact folder sets have priority over old mappings left by migration.
    for item in native:
        candidates = [r for r in unused.values() if key(r)==key(item)]
        if candidates:
            chosen = min(candidates,key=lambda r:(r['name']!=item['name'],mapping.get(r['id'])!=item['id']))
            assigned[item['id']] = unused.pop(chosen['id'])['id']
    for item in native:
        if item['id'] in assigned:
            continue
        candidates = [r for r in unused.values()
                      if set(key(r)) < set(key(item)) and key(r)[0]==key(item)[0]
                      and (mapping.get(r['id'])==item['id'] or r['name']==item['name'])]
        if len(candidates)==1:
            assigned[item['id']] = unused.pop(candidates[0]['id'])['id']
    if unused:
        raise ValueError('检测到仅存在于桌面的项目，已保留原列表，请重新核对')
    order = []
    now = int(time.time()*1000)
    for item in native:
        ident = assigned.get(item['id'])
        if ident is None:
            ident = str(uuid.uuid4())
            local[ident] = {'id':ident,'createdAt':now,'updatedAt':now}
        local[ident].update(name=item['name'],rootPaths=[r['path'] for r in item['roots']])
        mapping[ident] = item['id']
        order.append(ident)
    result[KEYS[1]] = order
    return result


def save(home, before, after):
    path = Path(home)/'.codex-global-state.sqlite'
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=2)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if read_keys(db)!=before:
            raise ValueError('桌面项目已变化，未覆盖，请重试')
        for k in KEYS:
            if before.get(k)!=after[k]:
                db.execute("INSERT INTO settings(scope,key,value) VALUES('global',?,?) "
                           "ON CONFLICT(scope,key) DO UPDATE SET value=excluded.value",
                           (k,json.dumps(after[k],ensure_ascii=False,separators=(',',':'))))
        if read_keys(db)!=after:
            raise ValueError('桌面项目写入核对失败，已回滚')

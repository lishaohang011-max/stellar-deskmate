"""Map local desktop positions between the signed-in renderers, without copying owner IDs."""
import asyncio
import copy
import json
import time
import uuid
import sqlite3
from contextlib import closing
from pathlib import Path
from . import live_layout as m
from . import sidebar

SECTIONS='sidebar-custom-sections-v3'
ORDER='unified-sidebar-project-order-v1'
PREFIX='codex:project:'
GROUP='自动同步'
EXPAND='sidebar-project-expanded-v1-codex:'
PREF='flat-project-sidebar-preferences-v1'
LIST='sidebar-project-list-expanded-v1'
COLLAPSED='sidebar-collapsed-sections-v1'
PINNED='unified-sidebar-pinned-order-v1'

def read(db):
    owner=m.setting(db,'electron-renderer-content-owner')
    if not isinstance(owner,str) or owner=='signed-out':
        return None,{}
    scope='electron-owner-atoms:'+owner
    data={k:json.loads(v) for k,v in db.execute(
        'SELECT key,value FROM settings WHERE scope=? AND (key IN (?,?,?,?,?,?) OR key LIKE ?)',
        (scope,SECTIONS,ORDER,PREF,LIST,COLLAPSED,PINNED,EXPAND+'%'))}
    return scope,data

def state(home):
    with closing(m.readonly(Path(home)/m.DESK)) as db:
        return read(db)

def mapping(left,right):
    def keyed(rows):
        groups={}
        for r in rows:
            groups.setdefault(sidebar.key(r),[]).append(r['id'])
        return {k:v[0] for k,v in groups.items() if len(v)==1 and k}
    a,b=keyed(left),keyed(right)
    return {a[k]:b[k] for k in a.keys() & b.keys()}

def custom(data):
    entries=list(data.get(SECTIONS,{}).values())
    return entries[0] if len(entries)==1 else None

def group(data):
    entry=custom(data)
    return next((g for g in entry.get('sections',[]) if g.get('name')==GROUP),None) if entry else None

def project_sequence(src,ids):
    # The renderer stores only explicitly moved rows. Remaining rows follow
    # project-order. Codex stores grouped projects here too and filters them
    # at render time. Keep their slots so restoring a section is reversible.
    project={PREFIX+k:PREFIX+v for k,v in ids.items()}
    return list(dict.fromkeys(project[k] for k in [*src.get(ORDER,[]),*project]
                              if k in project))

def translate(src,dst,ids,native_id=None):
    result=copy.deepcopy(dst)
    project={PREFIX+k:PREFIX+v for k,v in ids.items()}
    if not ids:
        return result
    # Never keep a stale local project ID as a placeholder. Cloud entries
    # and non-project pins belong to this renderer and stay in place.
    for field in (ORDER,PINNED):
        if field==PINNED and field not in src and field not in dst:
            continue
        keys=iter(project_sequence(src,ids) if field==ORDER else
                  dict.fromkeys(project[k] for k in src.get(field,[]) if k in project))
        seq=[]
        for k in dst.get(field,[]):
            if k.startswith(PREFIX):
                k=next(keys,None)
            if k is not None:
                seq.append(k)
        result[field]=seq+list(keys)
    for k in list(result):
        if k.startswith(EXPAND):
            result.pop(k)
    for a,b in ids.items():
        if isinstance(src.get(EXPAND+a),bool):
            result[EXPAND+b]=src[EXPAND+a]
    for key in (LIST,COLLAPSED):
        if key in src:
            result[key]=copy.deepcopy(src[key])
        else:
            result.pop(key,None)
    if PREF in dst and PREF in src:
        for key in ('chatSortMode','projectSortMode','mode'):
            if key in src[PREF]:
                result[PREF][key]=src[PREF][key]
    origin=group(src)
    section=custom(result)
    if origin and section is not None:
        target=group(result)
        if not target and native_id:
            target=dict(id=str(uuid.uuid4()),name=GROUP,hostSectionIds={'local':native_id},
                        itemKeys=[],appearance=None)
            section.setdefault('sections',[]).append(target)
            section.setdefault('sectionOrder',[]).append('custom:'+target['id'])
        if target:
            source_key='custom:'+origin['id']
            target_key='custom:'+target['id']
            builtins={'pinned','orbit','agents','threads','chats'}
            desired=[target_key if k==source_key else k for k in custom(src).get('sectionOrder',[])
                     if k in builtins or k==source_key]
            if target_key in desired:
                section['sectionOrder']=list(dict.fromkeys(desired+section.get('sectionOrder',[])))
            reserved={i for g in section['sections'] if g!=target for i in g.get('itemKeys',[])}
            moved=[project[k] for k in origin['itemKeys'] if k in project and project[k] not in reserved]
            private=[k for k in target['itemKeys'] if not k.startswith(PREFIX)]
            target['itemKeys']=list(dict.fromkeys(moved+private))
            collapsed=section.setdefault('collapsedSectionIds',[])
            if origin['id'] in custom(src).get('collapsedSectionIds',[]):
                if target['id'] not in collapsed:collapsed.append(target['id'])
            elif target['id'] in collapsed:collapsed.remove(target['id'])
    return result

async def ensure_section(settings,name):
    async with sidebar.backend(settings,name) as worker:
        page=await worker.call('threadSection/list',{})
        for item in page.get('data',page.get('sections',[])):
            if item['name']==GROUP:
                return item['id']
        r=await worker.call('threadSection/create',{'name':GROUP})
        return r['section']['id']

def align(settings,source):
    target='A' if source=='B' else 'B'
    a,b=[Path(settings.profiles[k]['home']) for k in (source,target)]
    owner,src=state(a)
    scope,dst=state(b)
    if not owner or not scope:
        return []
    left,right=(m.desktop.rows(m.desktop.load(d)) for d in (a,b))
    ids=mapping(left,right)
    if not ids or len(ids)!=len(right) or len(ids)!=len(left):
        return []  # Never clear the target on a partial or ambiguous catalog.
    ids={r['id']:ids[r['id']] for r in left}
    native=None
    if group(src) and not group(dst) and custom(dst) is not None:
        native=asyncio.run(ensure_section(settings,target))
    after=translate(src,dst,ids,native)
    diff=sorted(k for k in set(dst)|set(after) if dst.get(k)!=after.get(k))
    if not diff:
        return []
    folder=settings.state_dir/'metadata-backups'
    folder.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect((b/m.DESK).as_uri()+'?mode=rw',uri=True,timeout=1)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        if read(db)!=(scope,dst) or state(a)!=(owner,src):
            raise ValueError('侧栏发生变化，已取消本次更新')
        with (folder/f'view-{target}-{time.time_ns()}.json').open('x',encoding='utf8') as f:
            json.dump({k:dst.get(k) for k in diff},f)
        for k in diff:
            if k not in after:
                db.execute('DELETE FROM settings WHERE scope=? AND key=?',(scope,k))
                continue
            db.execute('INSERT INTO settings(scope,key,value) VALUES(?,?,?) ON CONFLICT(scope,key) DO UPDATE SET value=excluded.value',
                       (scope,k,json.dumps(after[k],ensure_ascii=False,separators=(',',':'))))
        if read(db)!=(scope,after):
            raise ValueError('侧栏复核失败')
    return diff

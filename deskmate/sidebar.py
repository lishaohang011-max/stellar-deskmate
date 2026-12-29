"""Synchronize local project pointers via Codex project APIs, never chat contents."""
import argparse
import asyncio
from contextlib import asynccontextmanager, contextmanager
import hashlib
import json
import ntpath
import os
from pathlib import Path
import sys
import time

from . import desktop_projects as desktop
from .config import Settings
from .manager import profile_env
from .worker import Worker


@asynccontextmanager
async def backend(settings, name):
    worker = Worker(name, [settings.codex, 'app-server'], env=profile_env(settings, name),
                    on_event=lambda _: None, on_request=lambda _: None,
                    on_disconnect=lambda: None, timeout=10)
    try:
        await worker.start({'clientInfo': {'name': 'stellar-projects', 'version': '1'},
                            'capabilities': {'experimentalApi': True}})
        yield worker
    finally:
        await worker.close()


async def listing(worker):
    rows, seen = [], set()
    params = {'limit': 100, 'sortKey': 'position', 'sortDirection': 'asc'}
    while True:
        page = await worker.call('project/list', params)
        for project in page['data']:
            rows.append({key: project[key] for key in ('id', 'name', 'roots')})
        cursor = page.get('nextCursor')
        if not cursor:
            if len({p['id'] for p in rows}) != len(rows):
                raise ValueError('项目列表已变化，请重新同步')
            return rows
        if cursor in seen:
            raise ValueError('重复分页标记')
        seen.add(cursor)
        params['cursor'] = cursor


def key(row):
    return tuple(ntpath.normcase(ntpath.normpath(root['path'])) for root in row['roots'])


async def read_all(settings, names):
    limit = asyncio.Semaphore(3)
    async def read(name):
        async with limit:
            async with backend(settings, name) as worker:
                return await listing(worker)
    results = await asyncio.gather(*(read(n) for n in names), return_exceptions=True)
    for name, result in zip(names, results):
        if isinstance(result, BaseException):
            raise ValueError(f'{name} 项目读取失败 ({type(result).__name__})') from result
    return dict(zip(names, results))


def plan(data):
    # Pair exact paths first, then unambiguous extensions of a single folder set.
    # Match at most one row per profile per slot, even for repeated display names.
    slots = []
    for profile, rows in data.items():
        pending = []
        for row in rows:
            paths = key(row)
            if not paths or any(not ntpath.isabs(r['path']) for r in row['roots']):
                raise ValueError(f'{profile} 存在无法识别的项目路径')
            candidates = [s for s in slots if profile not in s['ids'] and key(s)==paths]
            if candidates:
                best = min(candidates, key=lambda s: s['name'] != row['name'])
                best['ids'][profile] = row['id']
            else:
                pending.append(row)
        for row in pending:
            paths = key(row)
            candidates = [s for s in slots if profile not in s['ids']
                          and s['name']==row['name'] and key(s)[0]==paths[0]
                          and (set(paths) < set(key(s)) or set(key(s)) < set(paths))]
            unique = sum(r['name']==row['name'] and key(r)[0]==paths[0] for r in rows)==1
            if unique and len(candidates)==1 and sum(
                s['name']==row['name'] and key(s)[0]==paths[0] for s in slots)==1:
                slot = candidates[0]
                slot['ids'][profile] = row['id']
                if len(paths)>len(key(slot)):
                    slot['roots'] = row['roots']
            else:
                slots.append(dict(name=row['name'], roots=row['roots'], ids={profile:row['id']}))
    return slots


def signature(rows):
    return [(p['name'], key(p)) for p in rows]


def fingerprint(row):
    return hashlib.sha256(json.dumps([row['name'],key(row)]).encode()).hexdigest()


async def apply(worker, name, original, slots):
    if await listing(worker) != original:
        raise ValueError(f'{name} 项目发生变化，请重试')
    local = {r['id']:r for r in original}
    order = list(local)
    desired, counts = [], {}
    for slot in slots:
        ident = slot['ids'].get(name)
        fields = {'name':slot['name'], 'roots':slot['roots']}
        stamp = fingerprint(slot)
        counts[stamp] = counts.get(stamp, 0)+1
        if ident is None:
            result = await worker.call('project/create', {
                **fields, 'idempotencyKey':f"stellar-sidebar:{stamp}:{counts[stamp]}"})
            ident = result['project']['id']
            if ident in local or ident in desired:
                raise ValueError('项目标识冲突，已停止操作')
        elif signature([local[ident]]) != signature([slot]):
            if not set(key(local[ident])) <= set(key(slot)):
                raise ValueError('不允许移除已有根目录')
            await worker.call('project/update', {'projectId':ident, **fields})
        desired.append(ident)
    latest = await listing(worker)
    order = [r['id'] for r in latest]
    if set(order)!=set(desired):
        raise ValueError(f'{name} 项目数量发生变化，请重试')
    for index, ident in enumerate(desired):
        if order[index]!=ident:
            await worker.call('project/move', {'projectId':ident, 'beforeProjectId':order[index]})
            order.remove(ident)
            order.insert(index,ident)
    if signature(await listing(worker))!=signature(slots):
        raise ValueError(f'{name} 项目核对未通过')


@contextmanager
def exclusive(folder):
    folder.mkdir(exist_ok=True, parents=True)
    with (folder/'sidebar.lock').open('a+b') as handle:
        handle.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


async def sync(settings, write=False, leader='A', desktop_first=False):
    removed = settings.source_path.parent/'manager-removed.json'
    hidden = set(json.loads(removed.read_text(encoding='utf-8-sig'))) if removed.exists() else set()
    names = [name for name in settings.profiles if name not in hidden]
    if leader in names:
        names.remove(leader)
        names.insert(0, leader)
    if len(names)<2:
        return {'profiles':len(names), 'changed':[]}
    for name in names:
        if not Path(settings.profiles[name]['home']).is_dir():
            raise ValueError(f'{name} 配置目录不可用')
    data = await read_all(settings,names)
    homes = {n:settings.profiles[n]['home'] for n in names}
    views = {n:desktop.load(homes[n]) for n in names}
    sources = dict(data)
    for n,state in views.items():
        if state:
            sources[('desktop',n)] = desktop.rows(state)
    if desktop_first and views.get(leader):
        sources = {('desktop',leader):desktop.rows(views[leader]), **sources}
    slots = plan(sources)
    changed = [n for n in names if signature(data[n])!=signature(slots)]
    report = {'before':{n:len(data[n]) for n in names}, 'projects':len(slots), 'changed':changed}
    if changed and write:
        folder = settings.state_dir/'metadata-backups'
        folder.mkdir(parents=True,exist_ok=True)
        with (folder/f'sidebar-{time.time_ns()}.json').open('x',encoding='utf-8') as f:
            json.dump(data,f,ensure_ascii=False)
        for name in changed:
            async with backend(settings, name) as worker:
                await apply(worker,name,data[name],slots)
        data = await read_all(settings,names)
        final = data
        if any(signature(rows)!=signature(slots) for rows in final.values()):
            raise ValueError('项目同步期间有改动，请重试')
    report['desktopChanges'] = []
    if not changed or write:
        updates = {}
        for n,view in views.items():
            if view is None or not data[n]:
                continue
            updated = desktop.project_view(homes[n],view,data[n])
            if updated!=view:
                updates[n] = updated
        report['desktopChanges'] = list(updates)
        if updates and write:
            folder = settings.state_dir/'metadata-backups'
            folder.mkdir(parents=True,exist_ok=True)
            with (folder/f'desktop-{time.time_ns()}.json').open('x',encoding='utf-8') as f:
                json.dump({n:views[n] for n in updates},f,ensure_ascii=False)
            for n,updated in updates.items():
                desktop.save(homes[n],views[n],updated)
            for n in updates:
                if signature(desktop.rows(desktop.load(homes[n])))!=signature(slots):
                    raise ValueError('桌面项目复核失败')
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config',required=True)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--window-labels',action='store_true')
    args = parser.parse_args()
    settings = Settings.load(args.config)
    if args.apply and (settings.source_path.parent/'independent.flag').exists():
        print(json.dumps({'independent':True,'changed':[]}))
        return 0
    if args.window_labels:
        result = {}
        for name,profile in settings.profiles.items():
            state = desktop.load(profile['home'])
            if state:
                result[name] = [r['name'] for r in desktop.rows(state)]
        print(json.dumps(result))
        return 0
    try:
        with exclusive(settings.state_dir):
            report = asyncio.run(asyncio.wait_for(sync(settings,args.apply,leader='B'),45))
            if args.apply and all(k in settings.profiles for k in 'AB'):
                from . import pair_view,live_layout
                removed=settings.source_path.parent/'manager-removed.json'
                hidden=set(json.loads(removed.read_text(encoding='utf-8-sig'))) if removed.exists() else set()
                homes=[Path(settings.profiles[n]['home']) for n in 'AB']
                if not hidden.intersection('AB') and all((d/live_layout.DESK).is_file() and (d/live_layout.STATE).is_file() for d in homes):
                    report['rendererChanges']=len(pair_view.align(settings,'B'))
                    report['threadOrders']=live_layout.mirror_orders(settings,'B')
        print(json.dumps(report))
        return 0
    except Exception as exc:
        print(str(exc) if isinstance(exc,ValueError) else '项目同步失败 '+type(exc).__name__,file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())

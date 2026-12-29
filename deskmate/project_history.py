"""Read-only, project-scoped views between the two local Stellar windows.

The actual desktop's app-server remains the only destination for local requests.
Foreign history uses viewer-specific IDs to avoid native owner-window IPC.
"""
import asyncio
import json
import ntpath
import os
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

from .server import Service, BASE_ENV
from . import live_layout as monitor
from .native_status import NativeObserver
from .worker import MAX_LINE, Worker

READ = {'thread/read', 'thread/turns/list', 'thread/items/list', 'thread/items/read',
        'thread/timeline/list', 'thread/goal/get', 'thread/queue/list', 'thread/attachment/list'}


class LiveStatus:
    """Translate source status notifications to viewer IDs."""

    def __init__(self, history, emit):
        self.history = history
        self.emit = emit
        self.statuses = {}
        self.observer = NativeObserver(self)
        self.started = False
        self.watch_lock = asyncio.Lock()
        self.watched = []
        self.native = set()
        self.poller = None
        self.dirty = asyncio.Event()

    async def prime(self,rows):
        """Populate the first response before a late-joining desktop renders it."""
        ids=[self.history.ids[r["id"]][0] for r in rows if r["id"] in self.history.ids]
        if ids and self.history.enabled():
            home=self.history.settings.profiles[self.history.source]["home"]
            try:
                saved=await asyncio.to_thread(saved_statuses,home,ids)
                for ident,status in saved.items():
                    if ident not in self.native:
                        if ident in self.statuses and self.statuses[ident]!=status:
                            self.publish(ident,status)
                        else:
                            self.statuses[ident]=status
            except (OSError,sqlite3.Error):
                pass
        self.overlay(rows)

    async def watch(self, aliases):
        original_ids = list(dict.fromkeys(
            self.history.ids[alias][0] for alias in aliases if alias in self.history.ids))
        if not original_ids:
            return
        self.watched = list(dict.fromkeys(original_ids + self.watched))[:128]
        self.dirty.set()
        if self.poller is None:
            self.poller = asyncio.create_task(self.poll_saved_status())
        try:
            async with self.watch_lock:
                if not self.started:
                    self.started = await self.observer.start()
                if self.started:
                    await self.observer.observe(original_ids)
        except OSError:
            # Showing saved history still works without the native observer.
            return

    async def poll_saved_status(self):
        source = self.history.settings.profiles[self.history.source]['home']
        while True:
            try:
                if self.history.enabled():
                    ids = [ident for ident in self.watched if ident not in self.native]
                    statuses = await asyncio.to_thread(saved_statuses, source, ids)
                    for ident, status in statuses.items():
                        if ident not in self.native:
                            self.publish(ident, status)
            except (OSError, ValueError, sqlite3.Error):
                pass
            try:
                await asyncio.wait_for(self.dirty.wait(), 30)
            except asyncio.TimeoutError:
                pass
            self.dirty.clear()

    async def close(self):
        if self.poller:
            self.poller.cancel()
            await asyncio.gather(self.poller, return_exceptions=True)
        await self.observer.close()

    async def external_status(self, thread_id, status):
        if self.history.enabled() and isinstance(status, dict):
            if status.get('type') == 'notLoaded':
                self.native.discard(thread_id)
                self.dirty.set()
            else:
                self.native.add(thread_id)
            self.publish(thread_id, status)

    def publish(self, thread_id, status):
        if status.get('type') not in ('active', 'idle', 'notLoaded', 'systemError'):
            return
        if self.statuses.get(thread_id) == status:
            return
        self.statuses[thread_id] = status
        for alias, (original, _) in self.history.ids.items():
            if original == thread_id:
                self.emit({'method': 'thread/status/changed',
                           'params': {'threadId': alias, 'status': status}})

    def overlay(self, rows):
        for row in rows:
            ref = self.history.ids.get(row['id'])
            if ref and ref[0] in self.statuses:
                row['status'] = self.statuses[ref[0]]


def saved_statuses(home, ids):
    """Read recent persisted turn state. Old interrupted writes expire to unknown."""
    if not ids:
        return {}
    db = Path(home) / 'thread_history_1.sqlite'
    statuses = {}
    recent = time.time() - 300
    uncertain = []
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro', uri=True, timeout=.25)) as con:
        for ident in ids:
            row = con.execute(
                'SELECT status, started_at, completed_at FROM thread_turns '
                'WHERE thread_id=? ORDER BY rollout_ordinal DESC LIMIT 1', (ident,)
            ).fetchone()
            if row is None:
                continue
            state, started, completed = row
            if state == 'inProgress' and completed is None and (started or 0) >= recent:
                statuses[ident] = {'type': 'active', 'activeFlags': []}
            elif state=='inProgress' and completed is None:
                uncertain.append(ident)
                statuses[ident]={'type':'notLoaded'}
            elif state in ('completed', 'failed', 'interrupted'):
                statuses[ident] = {'type': 'idle'}
            else:
                statuses[ident] = {'type': 'notLoaded'}
    # A long running turn may predate this window. Inspect only the mtime of
    # the owner's rollout, never the transcript. Native status remains authoritative.
    if uncertain and (Path(home)/monitor.STATE).is_file():
        with closing(monitor.readonly(Path(home)/monitor.STATE)) as con:
            if not {'rollout_path','archived','id'} <= {r[1] for r in con.execute('pragma table_info(threads)')}: return statuses
            for ident in uncertain:
                row=con.execute('SELECT rollout_path FROM threads WHERE id=? AND archived=0',(ident,)).fetchone()
                if not row or not row[0]:
                    continue
                try:
                    path=Path(row[0]).resolve()
                    if Path(canonical(str(path))).is_relative_to(Path(canonical(str(Path(home).resolve())))) and path.stat().st_mtime>=recent:
                        statuses[ident]={'type':'active','activeFlags':[]}
                except OSError:
                    continue
    return statuses


def canonical(path):
    return ntpath.normcase(ntpath.normpath(path.removeprefix('\\\\?\\')))


def roots(home):
    # Local desktop project IDs differ between configurations. Do not touch
    # the state database if the installed schema is unknown.
    db = Path(home) / 'state_5.sqlite'
    con = sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=.25)
    try:
        groups = {}
        for project, path in con.execute('SELECT project_id,path FROM project_roots ORDER BY position'):
            groups.setdefault(project, []).append(canonical(path))
        return {key: tuple(sorted(value)) for key, value in groups.items()}
    finally:
        con.close()


class History:
    def __init__(self, settings, viewer, config):
        self.settings, self.viewer, self.config = settings, viewer, config
        self.source = {'A':'B', 'B':'A'}.get(viewer)
        self.cache = {}
        self.ids = {}
        self.lock = asyncio.Lock()
        self.worker = self.idle = None
        self.local = {}
        self.remote = {}
        self.assignments = {}
        self.monitoring = False
        self.receive_only = (config.parent/'receive-B-in-A.flag').exists()

    def enabled(self):
        if self.receive_only:
            if self.viewer!='A' or not (self.config.parent/'receive-B-in-A.flag').exists():
                return False
        elif (self.config.parent/'independent.flag').exists():
            return False
        if not self.source or self.source not in self.settings.profiles:
            return False
        removed = self.config.parent / 'manager-removed.json'
        if removed.exists():
            hidden = json.loads(removed.read_text(encoding='utf-8-sig'))
            if self.viewer in hidden or self.source in hidden:
                return False
        return True

    async def close(self):
        if self.idle:
            self.idle.cancel()
        if self.worker:
            worker, self.worker = self.worker, None
            await worker.close()

    async def _catalog_call(self, profile, method, params):
        if profile != self.source or method not in READ | {'thread/list', 'thread/search'}:
            raise ValueError('read only')
        if self.idle:
            self.idle.cancel()
        if not self.worker or self.worker.closed:
            env = {k:v for k,v in os.environ.items() if k.upper() in BASE_ENV}
            env['CODEX_HOME'] = self.settings.profiles[profile]['home']
            def deny(_):
                raise ValueError('read only')
            self.worker = Worker(profile, [self.settings.codex, 'app-server'], env=env,
                                 on_event=lambda _: None, on_request=deny,
                                 on_disconnect=lambda: None, timeout=10)
            try:
                await self.worker.start({'clientInfo': {'name':'stellar-history','version':'1'},
                                         'capabilities': {'experimentalApi': True}})
            except BaseException:
                await self.close()
                raise
        try:
            return await self.worker.call(method, params)
        finally:
            self.idle = asyncio.get_running_loop().call_later(4, lambda: asyncio.create_task(self.close()))

    def load_projects(self):
        source_home = self.settings.profiles[self.source]['home']
        self.local = roots(self.settings.profiles[self.viewer]['home'])
        self.remote = roots(source_home)
        self.assignments = {}
        db = Path(source_home) / '.codex-global-state.sqlite'
        if db.exists():
            from .desktop_projects import load
            from .project_metadata import KEYS
            desktop = load(source_home)
            host = 'local:' + str(Path(source_home))
            mappings = next((m for k,m in desktop.get(KEYS[2], {}).items()
                             if k.casefold() == host.casefold()), {})
            with closing(sqlite3.connect(db.as_uri()+'?mode=ro', uri=True, timeout=.25)) as con:
                record = con.execute("SELECT value FROM settings WHERE scope='global' "
                                     "AND key='thread-project-assignments'").fetchone()
            if record:
                for ident, entry in json.loads(record[0]).items():
                    if isinstance(entry, dict) and entry.get('projectKind') == 'local':
                        project = entry.get('projectId')
                        self.assignments[ident] = mappings.get(project, project)

    def project(self, row):
        # Use the source sidebar's explicit assignment. A working directory
        # alone does not put a conversation in a project.
        source_id = self.assignments.get(row['id'], row.get('projectId'))
        paths = self.remote.get(source_id)
        if paths is None or list(self.remote.values()).count(paths) != 1:
            return None
        matches = [key for key, value in self.local.items() if value == paths]
        return matches[0] if len(matches) == 1 else None

    def view(self, row, project):
        original = row['id']
        alias = monitor.alias(self.viewer, self.source, project, original)
        self.ids[alias] = original, project
        item = dict(row, id=alias, projectId=project, canAcceptDirectInput=False,
                    sessionId=alias, path=None, forkedFromId=None, parentThreadId=None,
                    attachedToThreadId=None, section=None)
        if not item.get('name') and not item.get('preview'):
            item['name'] = '共享聊天'
        return item

    async def catalog(self, method, params):
        query = {k:v for k,v in params.items() if k not in ('projectId','limit','cursor','cwd','cwds')}
        query.update(limit=100, useStateDbOnly=True)
        key = (method, json.dumps(query, sort_keys=True))
        if key in self.cache and (self.cache[key][0] > time.monotonic() or
                                  (self.monitoring and method=='thread/list')):
            return self.cache[key][1]
        self.load_projects()
        if not self.receive_only and not set(self.local.values()).intersection(self.remote.values()):
            return []
        rows = []
        seen = set()
        thread_ids = set()
        for _ in range(100):
            page = await self._catalog_call(self.source, method, query)
            for row in page['data']:
                project = self.project(row)
                ident = row['id']
                if self.receive_only and (row.get('source') not in ('vscode','cli','exec') or row.get('archived')):
                    continue
                if (project or self.receive_only) and ident not in thread_ids and not row.get('ephemeral'):
                    thread_ids.add(ident)
                    rows.append(self.view(row, project))
            cursor = page.get('nextCursor')
            if not cursor or cursor in seen:
                break
            seen.add(cursor)
            query['cursor'] = cursor
        if len(self.cache) >= 3:
            self.cache.clear()
        self.cache[key] = (time.monotonic()+10, rows)
        return rows

    async def resolve_alias(self, ident):
        if not isinstance(ident, str):
            return False
        if ident in self.ids:
            return True
        # The desktop may restore a saved UUIDv5 before its first thread/list.
        try:
            if uuid.UUID(ident).version != 5 or not self.enabled():
                return False
            self.cache.clear()
            await self.snapshot()
        except (ValueError, OSError, sqlite3.Error):
            return False
        return ident in self.ids

    async def snapshot(self):
        async with self.lock:
            if not self.enabled():
                self.cache.clear()
                return {}
            rows = await self.catalog('thread/list', {'archived':False})
            return {row['id']:row for row in rows}

    async def follow(self, live):
        homes={k:self.settings.profiles[k]['home'] for k in (self.viewer,self.source)}
        watcher=monitor.Changes(homes)
        previous=stamp=layouts=None
        retry=True
        try:
            while True:
                try:
                    changes=watcher.changed()
                    if not self.enabled():
                        if previous:
                            publish_changes(previous,{},live.emit)
                        self.cache.clear()
                        previous,stamp,layouts={},None,None
                        retry=True
                    else:
                        if (self.source,monitor.TURNS) in changes:
                            live.dirty.set()
                        inspect=retry or any(f!=monitor.TURNS for _,f in changes)
                        if inspect:
                            now={k:monitor.layout(v) for k,v in homes.items()}
                            moved=layouts is not None and layouts!=now
                            if moved and not self.receive_only:
                                now=await asyncio.to_thread(monitor.reconcile,self.settings,layouts)
                                for project in roots(homes[self.viewer]):
                                    live.emit({'method':'project/changed','params':{
                                        'projectId':project,'changeType':'updated'}})
                            layouts=now
                            latest=monitor.chat_stamp(homes[self.source])
                            if moved or stamp!=latest:
                                if stamp is not None or moved:
                                    self.cache.clear()
                                current=await self.snapshot()
                                self.monitoring=True
                                if previous is not None:
                                    await live.prime(list(current.values()))
                                    publish_changes(previous,current,live.emit)
                                if previous is None or current.keys()!=previous.keys():
                                    await live.watch(list(current))
                                previous,stamp=current,latest
                        retry=False
                except Exception as exc:
                    self.monitoring=False
                    retry=True
                    print('Stellar refresh unavailable:',type(exc).__name__,file=sys.stderr)
                    await asyncio.sleep(3)
                await watcher.wait()
        finally:
            self.monitoring=False
            watcher.close()

    async def merge(self, method, params, result):
        if params.get('cursor') or params.get('archived') or not self.enabled():
            return
        async with self.lock:
            rows = await self.catalog(method, params)
            dirs = params.get('cwd') or params.get('cwds') or []
            if isinstance(dirs, str):
                dirs = [dirs]
            wanted = {canonical(d) for d in dirs}
            extra = [r for r in rows if (not params.get('projectId') or r['projectId']==params['projectId'])
                     and (params.get('projectId') or not wanted or canonical(r['cwd']) in wanted)]
            local = result['data']
            original_ids = {self.ids[r['id']][0] for r in extra}
            local_ids = {r['id'] for r in local}
            # A known source ID already present locally must appear once.
            # Use the source row so the project membership agrees with A.
            if original_ids & local_ids:
                local = [r for r in local if r['id'] not in original_ids]
            if extra:
                field = {'updated_at':'updatedAt','recency_at':'recencyAt'}.get(params.get('sortKey'),'createdAt')
                result['data'] = sorted(local + extra, key=lambda r:r.get(field) or 0,
                                        reverse=params.get('sortDirection')!='asc')

    async def read(self, method, params):
        alias = params['threadId']
        if not self.enabled() or (method not in READ and method not in ('thread/resume','thread/unsubscribe')):
            raise ValueError('read only')
        if method == 'thread/unsubscribe':
            return {'status':'notSubscribed'}
        async with self.lock:
            original, project = self.ids[alias]
            self.load_projects()
            if not (self.receive_only and project is None) and (project not in self.local or self.local[project] not in self.remote.values()):
                raise ValueError('project removed')
            # Recheck membership on each page, including aliases retained after a move.
            if method not in ('thread/read','thread/resume'):
                meta = await self._catalog_call(self.source, 'thread/read',
                                                {'threadId':original,'includeTurns':False})
                if self.project(meta['thread']) != project or meta['thread'].get('archived'):
                    raise ValueError('outside shared projects')
            query = dict(params, threadId=original)
            if method=='thread/resume':
                response = await Service._read_only_resume(self, self.source, query)
            else:
                response = await self._catalog_call(self.source, method, query)
            if 'thread' in response:
                if project != self.project(response['thread']):
                    raise ValueError('outside shared projects')
                response = dict(response, thread=self.view(response['thread'], project))
            return response


def publish_changes(before, after, emit):
    # Notifications only update the viewer. No writes to the other account.
    for alias in before.keys() - after.keys():
        emit({'method':'thread/archived','params':{'threadId':alias}})
    for alias, row in after.items():
        old = before.get(alias)
        if old is None or any(old.get(k) != row.get(k) for k in ('updatedAt','preview','recencyAt')):
            emit({'method':'thread/started','params':{'thread':row}})
        if old and old.get('name') != row.get('name'):
            emit({'method':'thread/name/updated',
                  'params':{'threadId':alias,'threadName':row.get('name')}})


async def relay(settings, viewer, args, config):
    history = History(settings, viewer, config)
    env = {k:v for k,v in os.environ.items() if not k.startswith('DESKMATE_') and k!='CODEX_CLI_PATH'}
    proc = await asyncio.create_subprocess_exec(settings.codex, *args, env=env, limit=MAX_LINE,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    from .continuation import Continuations, NativeCalls, RoutingError
    native = NativeCalls(proc.stdin)
    continuations = Continuations(history,native.call)
    loop = asyncio.get_running_loop()
    incoming = asyncio.Queue()
    pending = {}
    tasks = set()

    def pump():
        try:
            for line in sys.stdin.buffer:
                loop.call_soon_threadsafe(incoming.put_nowait, line)
        finally:
            loop.call_soon_threadsafe(incoming.put_nowait, None)

    def emit(message):
        sys.stdout.buffer.write(json.dumps(message,ensure_ascii=False,separators=(',',':')).encode()+b'\n')
        sys.stdout.buffer.flush()

    live = LiveStatus(history, emit)

    # Small diagnostic receipt for the manager. No messages or auth data.
    receipt=settings.state_dir/('history-'+viewer+'.json')
    delivered=set()
    last_report=None
    def report(rows):
        nonlocal last_report
        for r in rows:
            if r.get('id') in history.ids:
                delivered.add(r['id'])
        active=sorted(a for a in delivered if a in history.ids and
                      live.statuses.get(history.ids[a][0],{}).get('type')=='active')
        value=dict(pid=os.getpid(),viewer=viewer,source=history.source,
                   shared=len(delivered),active=active)
        if value!=last_report:
            try:
                tmp=receipt.with_suffix('.'+str(os.getpid())+'.tmp')
                tmp.write_text(json.dumps(value),encoding='utf8')
                os.replace(tmp,receipt)
                last_report=value
            except OSError:
                pass
    def announce(msg):
        emit(msg)
        if msg['method']=='thread/started':
            report([msg['params']['thread']])
        elif msg['method']=='thread/status/changed':
            report([])
        elif msg['method']=='thread/archived':
            delivered.discard(msg['params']['threadId'])
            report([])
    live.emit=announce

    def schedule(job):
        task = asyncio.create_task(job)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def answer(msg):
        try:
            params=msg['params']
            method=msg['method']
            if method=='turn/start':
                data=await continuations.send(params)
            elif method=='mcpServerStatus/list':
                # Tools always belong to the sending account, never the history owner.
                query=dict(params)
                target=continuations.targets.get(query.pop('threadId'))
                if target:
                    query['threadId']=target
                data=await native.call(method,query)
            elif method in ('turn/interrupt','turn/steer') and params['threadId'] in continuations.targets:
                data=await native.call(method,dict(params,threadId=continuations.targets[params['threadId']]))
            else:
                data=await history.read(method,params)
            thread = data.get('thread')
            if thread:
                await live.prime([thread])
        except RoutingError as exc:
            emit({'id':msg['id'],'error':{'code':-32001,'message':str(exc)}})
            return
        except Exception as exc:
            reason='接续结果未确认，请先检查当前账号的接续聊天，避免重复发送。' if msg['method']=='turn/start' else '共享记录不可用或该操作仅能在来源窗口执行。'
            print('Stellar request',msg['method'],type(exc).__name__,file=sys.stderr)
            emit({'id':msg['id'],'error':{'code':-32001,'message':reason}})
            return
        emit({'id':msg['id'],'result':data})
        if thread:
            await live.watch([thread['id']])

    async def upload():
        while (line := await incoming.get()) is not None:
            msg = json.loads(line)
            method, params = msg.get('method'), msg.get('params') or {}
            if method and isinstance(params,dict) and 'id' in msg:
                try:
                    shared = await history.resolve_alias(params.get('threadId'))
                except Exception as exc:
                    print('Stellar lookup unavailable:', type(exc).__name__, file=sys.stderr)
                    shared = False
                if shared:
                    schedule(answer(msg))
                    continue
                if method in ('thread/list','thread/search'):
                    pending[msg['id']] = (method,params)
            proc.stdin.write(line)
            await proc.stdin.drain()
        proc.stdin.close()

    following = False

    async def combine(msg, request):
        nonlocal following
        try:
            await history.merge(*request, msg['result'])
            rows = msg['result'].get('data', [])
            await live.prime(rows)
        except Exception as exc:
            print('Stellar shared list unavailable:',type(exc).__name__,file=sys.stderr)
        emit(msg)
        report(msg['result'].get('data',[]))
        if not following and request[0]=='thread/list':
            following = True
            schedule(history.follow(live))
        await live.watch([row['id'] for row in msg['result'].get('data', [])])

    threading.Thread(target=pump,daemon=True).start()
    upload_task=asyncio.create_task(upload())
    try:
        while line := await proc.stdout.readline():
            if pending or native.pending or continuations.views:
                msg = json.loads(line)
                if native.consume(msg):
                    continue
                copy_event=continuations.mirror(msg)
                if copy_event:
                    emit(copy_event)
                if 'method' not in msg and msg.get('id') in pending:
                    request = pending.pop(msg['id'])
                    if 'result' in msg:
                        schedule(combine(msg, request))
                        continue
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
    finally:
        upload_task.cancel()
        for task in list(tasks):
            task.cancel()
        await asyncio.gather(upload_task,*tasks,return_exceptions=True)
        await live.close()
        await history.close()
        proc.stdin.close()
    return await proc.wait()



"""Profile isolation and catalog routing, independent of OS/transport."""
from __future__ import annotations

import asyncio
import copy
import inspect
import hashlib
import json
import ntpath
import secrets
import time
from dataclasses import dataclass
from .handoff import HandoffStore


class MirrorError(Exception):
    def __init__(self, message, code=-32001):
        super().__init__(message)
        self.code = code


@dataclass
class Snapshot:
    method: str
    query: str
    rows: list
    read_states: dict
    offset: int
    expires: float


READ_METHODS = frozenset({
    'thread/read', 'thread/turns/list', 'thread/items/list', 'thread/items/read',
    'thread/timeline/list', 'thread/goal/get', 'thread/queue/list',
    'thread/attachment/list', 'thread/attachmentOwner/list', 'thread/memory/read',
    'thread/backgroundTerminals/list',
})
SHARED_PREFIXES = ('thread/', 'turn/', 'item/', 'project/')


class Hub:
    def __init__(self, backends, *, snapshot_ttl=60, max_rows=5000, handoff_path=None, history_exporter=None, verify_execution_login=None):
        if not backends:
            raise ValueError('At least one profile is required')
        self.backends = dict(backends)
        self.clients = {}
        self.thread_owners = {}
        self.project_owners = {}
        self.statuses = {}
        self.snapshots = {}
        self.snapshot_ttl = snapshot_ttl
        self.max_rows = max_rows
        self.project_order = []
        self.projects = {}
        self.project_aliases = {profile:{} for profile in backends}
        self.project_local_ids = {profile:{} for profile in backends}
        self._projects_loaded = False
        self._list_lock = asyncio.Lock()
        self.handoffs=HandoffStore(handoff_path)
        self._handoff_locks={}
        self._handoff_results={}
        self._mutation_locks={}
        self.history_exporter=history_exporter
        self.verify_execution_login=verify_execution_login
        self._disconnect_overlays=set()

    async def handoff(self,profile,source,owner,params):
        """An explicit native fork in the other account is an ownership handoff."""
        async with self._handoff_locks.setdefault(source,asyncio.Lock()):
            existing=self.handoffs.get(source)
            if existing:
                if existing.get('targetProfile')!=profile or existing.get('state')!='complete':
                    raise MirrorError('Handoff is reserved or already belongs to another window; inspect linkage before retrying')
                if source in self._handoff_results:return copy.deepcopy(self._handoff_results[source])
                return await self.backends[profile].call('thread/resume',{'threadId':existing['target']})
            original=(await self.backends[owner].call('thread/read',{'threadId':source,'includeTurns':False}))['thread']
            statuses=[original.get('status'),self.statuses.get(source)]
            if any(s and s.get('type')=='active' for s in statuses):
                raise MirrorError('The source task is still running. Stop it in its owning desktop window before handoff.')
            if original.get('status',{}).get('type') not in ('idle','notLoaded'):
                raise MirrorError('Source state is uncertain; reconnect its owning desktop window before handoff')
            path,cwd=original.get('path'),original.get('cwd')
            if not path or not cwd:raise MirrorError('No durable source history or original working directory; handoff is unavailable')
            verified_identity = await self.verify_execution_login(profile) if self.verify_execution_login is not None else None
            if self.history_exporter:
                try:path=self.history_exporter.snapshot(original)
                except (ValueError,OSError) as error:raise MirrorError(str(error)) from None
            identity=verified_identity
            if not identity:
                account=(await self.backends[profile].call('account/read',{'refreshToken':True})).get('account')
                if not account or account.get('type')!='chatgpt':raise MirrorError('Sign in to the target ChatGPT account before handoff')
                source_account=(await self.backends[owner].call('account/read',{'refreshToken':False})).get('account') or {}
                email=account.get('email')
                source_email=source_account.get('email')
                if email and source_email and email.casefold()==source_email.casefold():
                    raise MirrorError('Both windows use the same ChatGPT account. Sign in to a different account in the target window.')
                limits=await self.backends[profile].call('account/rateLimits/read',{})
                if limits.get('ordinaryUsageAllowed') is False:raise MirrorError('The target account has no available ordinary usage; choose another signed-in account')
                identity=limits.get('accountId') or account.get('chatgptAccountId') or account.get('email')
            if not identity:raise MirrorError('The target account identity could not be verified')
            record={'state':'pending','sourceProfile':owner,'targetProfile':profile,
                    'identityHash':hashlib.sha256(identity.encode()).hexdigest()[:12]}
            if not self.handoffs.reserve(source,record):raise MirrorError('Another handoff already reserved this task; refresh before continuing')
            # From this point a failed/ambiguous backend reply leaves a durable fence.
            # Never retry fork automatically after a disconnect: it may already exist.
            fork={'threadId':source,'path':path,'cwd':cwd,'deferGoalContinuation':True}
            for key in ('excludeTurns','lastTurnId','beforeTurnId'):
                if key in params:fork[key]=params[key]
            result=await self.backends[profile].call('thread/fork',fork)
            row=result.get('thread') or {}
            if not row.get('id') or row['id']==source:raise MirrorError('Target did not return a distinct continuation; handoff remains reserved')
            if ntpath.normcase(ntpath.normpath(row.get('cwd','')))!=ntpath.normcase(ntpath.normpath(cwd)):
                raise MirrorError('Target changed the working directory; handoff remains reserved')
            record.update(state='complete',target=row['id'])
            self.handoffs.complete(source,record)
            result=self._remember_result(profile,'thread/fork',result)
            self._handoff_results[source]=copy.deepcopy(result)
            await self.emit({'method':'thread/started','params':{'thread':result['thread']}})
            return result

    def attach(self, client_id, profile, send):
        if profile not in self.backends:
            raise MirrorError('Unknown account profile')
        self.clients[client_id] = (profile, send)

    def detach(self, client_id):
        self.clients.pop(client_id, None)

    async def emit(self, message, *, profile=None):
        for client_id, (owner, send) in list(self.clients.items()):
            if profile is not None and owner != profile:
                continue
            try:
                result = send(copy.deepcopy(message))
                if inspect.isawaitable(result):
                    await result
            except (ConnectionError, BrokenPipeError):
                self.detach(client_id)

    def remember(self, profile, rows, *, projects=False):
        owners = self.project_owners if projects else self.thread_owners
        for row in rows:
            ident = row.get('id')
            if not isinstance(ident, str):
                continue
            previous = owners.get(ident)
            if previous is not None and previous != profile:
                raise MirrorError('The same identifier occurs in two account stores; resolve it before mirroring', -32003)
            owners[ident] = profile

    def _remember_result(self, profile, method, result):
        if not isinstance(result, dict):
            return result
        if isinstance(result.get('thread'), dict):
            result=copy.deepcopy(result)
            row=result['thread']
            if row.get('projectId') in self.project_aliases[profile]:
                row['projectId']=self.project_aliases[profile][row['projectId']]
            self.remember(profile, [result['thread']])
        if isinstance(result.get('project'), dict):
            self.remember(profile, [result['project']], projects=True)
        return result

    async def request(self, client_id, method, params):
        thread_id=(params or {}).get('threadId')
        if thread_id and method not in READ_METHODS:
            async with self._mutation_locks.setdefault(thread_id,asyncio.Lock()):
                return await self._request(client_id,method,params)
        return await self._request(client_id,method,params)

    async def _request(self, client_id, method, params):
        if client_id not in self.clients:
            raise MirrorError('Unregistered mirror client')
        profile = self.clients[client_id][0]
        params = dict(params or {})
        if params.get('projectId'):
            if not self._projects_loaded:
                await self.catalog('project/list',{})
            params['projectId']=self.project_aliases[profile].get(params['projectId'],params['projectId'])
        if method in ('thread/list', 'thread/search', 'project/list'):
            return await self.catalog(method, params)
        if method=='project/import' and not params.get('threads') and not params.get('metadata'):
            if not self._projects_loaded:
                await self.catalog('project/list', {})
            key=params.get('idempotencyKey')
            if isinstance(key,str):
                canonical=self.project_aliases[profile].get(key,key)
                existing=self.projects.get(canonical)
                if existing and self.project_signature(existing)==self.project_signature(params):
                    return {'project':copy.deepcopy(existing)}
        if method == 'thread/loaded/list':
            if params.get('cursor'):
                raise MirrorError('Refresh the shared loaded-thread list instead of using a backend cursor', -32602)
            values = await asyncio.gather(*(b.call(method, {}) for b in self.backends.values()))
            return {'data': sorted({ident for value in values for ident in value['data']}), 'nextCursor': None}
        thread_id = params.get('threadId')
        if thread_id:
            owner = self.thread_owners.get(thread_id)
            if owner is None:
                # Rebuild only metadata before routing. Never trial a write against every account.
                await self.catalog('thread/list', {'limit': 100})
                owner = self.thread_owners.get(thread_id)
            if owner is None:
                raise MirrorError('Unknown thread owner; refresh its catalog before accessing it')
            if method=='thread/fork' and owner!=profile:
                return await self.handoff(profile,thread_id,owner,params)
            fence=self.handoffs.get(thread_id)
            if method == 'thread/resume' and (fence or owner != profile):
                viewer = getattr(self.backends[owner], 'view_history', None)
                if viewer is not None:
                    return self._remember_result(owner, method, await viewer({
                        key: params[key] for key in ('threadId', 'excludeTurns', 'initialTurnsPage') if key in params
                    }))
            if fence and method not in READ_METHODS and method not in ('thread/resume','thread/unsubscribe'):
                raise MirrorError('This original is read-only after handoff. Continue in '+fence.get('target','the pending continuation')+'.')
            if owner != profile:
                if method == 'thread/unsubscribe':
                    return {'status':'notSubscribed'}
                elif method == 'thread/resume':
                    # Rejoin/read only. Do not carry the viewer's policy, model, history or instructions.
                    params = {k: params[k] for k in ('threadId','excludeTurns','initialTurnsPage') if k in params}
                elif method in ('turn/start','turn/addUserMessage'):
                    raise MirrorError('此聊天由另一账号持有。请在当前窗口选择「分叉 → 创建聊天分支」，再发送以使用当前账号额度。')
                elif method not in READ_METHODS:
                    raise MirrorError(f'This task belongs to profile {owner}. View it here; use its owning window to change it.')
            if method in ('turn/start','turn/addUserMessage') and self.verify_execution_login is not None:
                await self.verify_execution_login(profile)
            result = await self.backends[owner].call(method, params)
            return self._remember_result(owner, method, result)
        project_id = params.get('projectId')
        if method=='thread/start' and project_id:
            if project_id not in self.projects:
                await self.catalog('project/list',{})
            local_id=self.project_local_ids[profile].get(project_id)
            if local_id is None:
                project=self.projects.get(project_id)
                if project is None:
                    raise MirrorError('Unknown shared project')
                created=await self.backends[profile].call('project/create',{
                    'idempotencyKey':'codex-deskmate:'+project_id,
                    'name':project['name'],'roots':project.get('roots',[]),
                    'metadata':{'codex-deskmate-canonical':project_id},
                })
                native=created.get('project')
                if not isinstance(native,dict) or not isinstance(native.get('id'),str):
                    raise MirrorError('Backend did not create the project metadata record',-32603)
                local_id=native['id']
                self.project_aliases[profile][local_id]=project_id
                self.project_local_ids[profile][project_id]=local_id
            params['projectId']=local_id
        if method.startswith('project/') and project_id:
            owner = self.project_owners.get(project_id)
            if owner is None:
                await self.catalog('project/list', {})
                owner = self.project_owners.get(project_id)
            if owner is None:
                raise MirrorError('Unknown project owner')
            return self._remember_result(owner, method, await self.backends[owner].call(method, params))
        return self._remember_result(profile, method, await self.backends[profile].call(method, params))

    @staticmethod
    def query_key(params):
        return json.dumps({k:v for k,v in params.items() if k not in ('limit','cursor')}, sort_keys=True, separators=(',',':'))

    async def catalog(self, method, params):
        limit = params.get('limit') or 50
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise MirrorError('Page limit must be between 1 and 100', -32602)
        now = time.monotonic()
        self.snapshots = {k:v for k,v in self.snapshots.items() if v.expires > now}
        key = self.query_key(params)
        cursor = params.get('cursor')
        if cursor:
            snap = self.snapshots.get(cursor)
            if snap is None or snap.method != method or snap.query != key:
                raise MirrorError('Expired, invalid or mismatched shared catalog cursor; refresh the first page', -32602)
            return self._page(snap, limit)
        if method!='project/list' and not self._projects_loaded:
            await self.catalog('project/list',{})
        async with self._list_lock:
            rows, read_states = [], {}
            for profile, backend in list(self.backends.items()):
                backend_cursor = None
                seen = set()
                while True:
                    request = {**params, 'limit': 100}
                    request.pop('cursor', None)
                    if backend_cursor:
                        request['cursor'] = backend_cursor
                    project_id=request.get('projectId')
                    if method!='project/list' and project_id:
                        local=self.project_local_ids[profile].get(project_id)
                        if local is None:
                            break
                        request['projectId']=local
                    result = await backend.call(method, request)
                    data = result.get('data')
                    if not isinstance(data, list) or not all(isinstance(x,dict) and isinstance(x.get('id'),str) for x in data):
                        raise MirrorError('Backend returned an unsupported catalog shape', -32603)
                    if method=='project/list':
                        canonical=[]
                        for project in data:
                            signature=self.project_signature(project)
                            ident=next((i for i,p in self.projects.items() if self.project_signature(p)==signature),project['id'])
                            self.project_aliases[profile][project['id']]=ident
                            self.project_local_ids[profile][ident]=project['id']
                            if ident==project['id'] and ident not in self.projects:
                                self.remember(profile,[project],projects=True)
                                self.projects[ident]=copy.deepcopy(project)
                            if not any(p['id']==ident for p in rows+canonical):
                                canonical.append(copy.deepcopy(self.projects[ident]))
                        rows.extend(canonical)
                    else:
                        self.remember(profile,data)
                        for thread in data:
                            row=copy.deepcopy(thread)
                            if row.get('projectId') in self.project_aliases[profile]:
                                row['projectId']=self.project_aliases[profile][row['projectId']]
                            rows.append(row)
                    read_states.update(result.get('readStates') or {})
                    if len(rows) > self.max_rows:
                        raise MirrorError('Catalog exceeds the configured metadata limit; narrow the query', -32002)
                    backend_cursor = result.get('nextCursor')
                    if not backend_cursor:
                        break
                    if backend_cursor in seen:
                        raise MirrorError('Backend repeated a pagination cursor', -32603)
                    seen.add(backend_cursor)
            sort_key = params.get('sortKey') or ('position' if method=='project/list' else 'created_at')
            if method=='project/list':
                self._projects_loaded=True
            field = {'created_at':'createdAt','updated_at':'updatedAt'}.get(sort_key,sort_key)
            descending = (params.get('sortDirection') or ('asc' if field=='position' else 'desc')) == 'desc'
            rows.sort(key=lambda row:(row.get(field) is not None,row.get(field) or 0,row['id']), reverse=descending)
            if field=='recencyAt':
                rows = [r for r in rows if r.get(field) is not None] + [r for r in rows if r.get(field) is None]
            snap = Snapshot(method,key,rows,read_states,0,now+self.snapshot_ttl)
            return self._page(snap,limit)

    @staticmethod
    def project_signature(project):
        roots=tuple(sorted(ntpath.normcase(ntpath.normpath(r['path'])) for r in project.get('roots',[]) if isinstance(r,dict) and isinstance(r.get('path'),str)))
        return project.get('name',''),roots

    def _page(self,snap,limit):
        result_rows = copy.deepcopy(snap.rows[snap.offset:snap.offset+limit])
        for row in result_rows:
            if snap.method != 'project/list' and row['id'] in self.statuses:
                row['status'] = copy.deepcopy(self.statuses[row['id']])
        offset=snap.offset+len(result_rows)
        next_cursor=None
        if offset < len(snap.rows):
            next_cursor='deskmate:'+secrets.token_urlsafe(18)
            self.snapshots[next_cursor]=Snapshot(snap.method,snap.query,snap.rows,snap.read_states,offset,snap.expires)
        result={'data':result_rows,'nextCursor':next_cursor}
        if snap.method != 'project/list':
            result['readStates']={r['id']:snap.read_states[r['id']] for r in result_rows if r['id'] in snap.read_states}
            result['backwardsCursor']=None
        return result

    async def notify(self,profile,event):
        if 'id' in event:
            raise MirrorError('Server requests/approvals must use their single owning client, not broadcast')
        method=event.get('method','')
        params=event.get('params') or {}
        if method=='thread/started' and isinstance(params.get('thread'),dict):
            event=copy.deepcopy(event);params=event['params']
            row=params['thread']
            if row.get('projectId') in self.project_aliases[profile]:
                row['projectId']=self.project_aliases[profile][row['projectId']]
            self.remember(profile,[params['thread']])
        if method=='thread/status/changed':
            ident=params.get('threadId')
            if ident:
                self.remember(profile,[{'id':ident}])
                self.statuses[ident]=copy.deepcopy(params.get('status'))
        # Account/config/tool identity never crosses account boundaries.
        await self.emit(event,profile=None if method.startswith(SHARED_PREFIXES) else profile)

    async def external_status(self,thread_id,status):
        """Accept a real status observation from native IPC, never a guessed timer."""
        if thread_id not in self.thread_owners:
            return
        if not isinstance(status,dict) or status.get('type') not in ('active','idle','notLoaded','systemError'):
            raise MirrorError('Unsupported native thread status')
        if self.statuses.get(thread_id)==status:
            return
        self.statuses[thread_id]=copy.deepcopy(status)
        await self.emit({'method':'thread/status/changed','params':{'threadId':thread_id,'status':status}})

    async def backend_disconnected(self,profile):
        for ident,owner in self.thread_owners.items():
            if owner==profile:
                self._disconnect_overlays.add(ident)
                await self.external_status(ident,{'type':'systemError'})

    async def backend_reconnected(self,profile):
        for ident in list(self._disconnect_overlays):
            if self.thread_owners.get(ident)!=profile:continue
            if self.statuses.get(ident,{}).get('type')=='systemError':
                self.statuses.pop(ident,None)
            self._disconnect_overlays.discard(ident)

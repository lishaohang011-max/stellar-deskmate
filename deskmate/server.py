"""Authenticated loopback service for stdio-facing native desktop adapters."""
from __future__ import annotations

import asyncio
import copy
import json
import os
import secrets
import uuid

from .hub import Hub, MirrorError,READ_METHODS
from .worker import MAX_LINE, Worker
from .wire import proof
from .history_export import HistoryExporter


BASE_ENV=('PATH','SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE','APPDATA',
          'LOCALAPPDATA','COMSPEC','PATHEXT','HOMEDRIVE','HOMEPATH','LANG','LC_ALL')
AUTH_OVERRIDES = {
    'CODEX_HOME', 'CODEX_CLI_PATH', 'CODEX_ACCESS_TOKEN', 'CODEX_API_KEY',
    'OPENAI_API_KEY', 'OPENAI_ORG_ID', 'OPENAI_PROJECT_ID',
    'OPENAI_IDENTITY_TOKEN_FILE', 'CODEX_SQLITE_HOME',
}


class DeferredBackend:
    def __init__(self,service,profile):self.service=service;self.profile=profile
    async def call(self,method,params):
        worker=self.service.workers.get(self.profile)
        if worker is not None and not worker.closed:return await worker.call(method,params)
        return await self.service._catalog_call(self.profile,method,params)

    async def view_history(self,params):
        return await self.service._read_only_resume(self.profile,params)


class Peer:
    def __init__(self,reader,writer,profile,env,argv):
        self.id=uuid.uuid4().hex;self.reader=reader;self.writer=writer
        self.profile=profile;self.env=env;self.argv=argv
        self.lock=asyncio.Lock();self.tasks=set();self.reverse={};self.counter=0
        self.initialized=False
    async def send(self,value):
        raw=(json.dumps(value,separators=(',',':'),ensure_ascii=False)+'\n').encode('utf-8')
        if len(raw)>MAX_LINE:raise MirrorError('Frame too large',-32600)
        async with self.lock:
            self.writer.write(raw);await self.writer.drain()


class Service:
    def __init__(self,settings,*,worker_factory=Worker):
        self.settings=settings;self.worker_factory=worker_factory
        self.server=None;self.port=None;self.workers={};self.peers={}
        self.catalog_workers={}
        self.ready={p:asyncio.Event() for p in settings.profiles}
        self.worker_locks={p:asyncio.Lock() for p in settings.profiles}
        self.token=secrets.token_urlsafe(32);self.observer=None
        self.hub=Hub({p:DeferredBackend(self,p) for p in settings.profiles},
                     handoff_path=settings.state_dir/'handoffs.sqlite3',
                     history_exporter=HistoryExporter([p['home'] for p in settings.profiles.values()],settings.state_dir/'history-exports'),
                     verify_execution_login=self._verify_execution_login)

    async def start(self):
        self.settings.state_dir.mkdir(parents=True,exist_ok=True)
        self.server=await asyncio.start_server(self._accept,'127.0.0.1',self.settings.port,limit=MAX_LINE)
        self.port=self.server.sockets[0].getsockname()[1]
        self._write_state()

    def _native_project_ids(self, profile, method, value):
        """Keep the desktop's migration cache keyed by its own project IDs."""
        if not isinstance(value, dict):
            return value
        ids = self.hub.project_local_ids[profile]
        def local(row, field):
            ident = row.get(field)
            if isinstance(ident, str) and ident in ids:
                row[field] = ids[ident]
        result = copy.deepcopy(value)
        if method == 'project/list':
            for row in result.get('data', []):
                local(row, 'id')
        elif method in ('thread/list', 'thread/search'):
            for row in result.get('data', []):
                local(row, 'projectId')
        if isinstance(result.get('project'), dict):
            local(result['project'], 'id')
        if isinstance(result.get('thread'), dict):
            local(result['thread'], 'projectId')
        local(result, 'projectId')
        return result

    async def _catalog_call(self,profile,method,params):
        if method=='thread/resume':return await self._read_only_resume(profile,params)
        allowed=READ_METHODS|{'thread/list','thread/search','project/list','project/read','thread/loaded/list','account/read','account/rateLimits/read'}
        if method not in allowed:
            raise MirrorError(f'账号 {profile} 窗口尚未打开。请在多开管理器中启动该账号后继续；不会在后台自动执行任务。')
        async with self.worker_locks[profile]:
            active=self.workers.get(profile)
            if active is not None and not active.closed:return await active.call(method,params)
            worker=self.catalog_workers.get(profile)
            if worker is None or worker.closed:
                if worker is not None:await worker.close()
                env={k:v for k,v in os.environ.items() if k.upper() in BASE_ENV}
                env['CODEX_HOME']=self.settings.profiles[profile]['home']
                async def reject(message):raise MirrorError('只读目录访问不能执行工具或批准请求')
                worker=self.worker_factory(profile,[self.settings.codex,'app-server'],env=env,
                    on_event=lambda m:None,on_request=reject,on_disconnect=lambda:None,
                    timeout=self.settings.request_timeout)
                self.catalog_workers[profile]=worker
                await worker.start({'clientInfo':{'name':'codex-deskmate-catalog','version':'0.2'},'capabilities':{'experimentalApi':True}})
            return await worker.call(method,params)

    async def _read_only_resume(self,profile,params):
        # The desktop uses resume even for viewing. Supply persisted history,
        # without sending a native resume, acquiring a writer or resuming goals.
        ident=params['threadId']
        result=await self._catalog_call(profile,'thread/read',{'threadId':ident,'includeTurns':False})
        thread=copy.deepcopy(result['thread'])
        if thread.get('historyMode')=='legacy':
            result=await self._catalog_call(profile,'thread/read',{'threadId':ident,'includeTurns':True})
            thread=copy.deepcopy(result['thread'])
        thread['canAcceptDirectInput']=False
        response={'thread':thread,'model':thread.get('model') or '',
                  'modelProvider':thread.get('modelProvider') or '', 'cwd':thread['cwd'],
                  'approvalPolicy':'never','approvalsReviewer':'user','sandbox':{'type':'readOnly','networkAccess':False}}
        if thread.get('reasoningEffort') is not None:response['reasoningEffort']=thread['reasoningEffort']
        response.update(itemsBackwardsCursor=None, turnsBackwardsCursor=None, itemsRevision=None)
        if params.get('initialTurnsPage') is not None and thread.get('historyMode')!='legacy':
            page={**params['initialTurnsPage'],'threadId':ident}
            response['initialTurnsPage']=await self._catalog_call(profile,'thread/turns/list',page)
        if thread.get('historyMode') == 'paginated':
            # A one-record descending page anchors its newest element inclusively.
            # nextCursor would instead skip that element. Never invent a cursor.
            anchor = dict(threadId=ident, limit=1, sortDirection='desc', deferImages=True)
            for kind in ('turns', 'items'):
                tail = await self._catalog_call(profile, 'thread/'+kind+'/list', anchor.copy())
                response[kind+'BackwardsCursor'] = tail.get('backwardsCursor')
                if kind == 'turns':
                    response['itemsRevision'] = tail.get('itemsRevision')
        return response

    async def _verify_execution_login(self, profile):
        worker = self.workers[profile]
        try:
            account = (await worker.call('account/read', {'refreshToken': False})).get('account')
            if not account or account.get('type') != 'chatgpt':
                raise MirrorError(f'请在官方 Codex 的账号 {profile} 窗口使用 ChatGPT 登录。')
            limits = await worker.call('account/rateLimits/read', {})
        except MirrorError as error:
            if any(marker in str(error).lower() for marker in ('401', 'unauthorized', 'token expired', 'refresh token')):
                raise MirrorError(f'账号 {profile} 的登录已失效，请在该官方窗口重新登录。', error.code) from None
            raise
        email = (account.get('email') or '').casefold()
        identity = limits.get('accountId') or account.get('chatgptAccountId') or account.get('id')
        if not identity and not email:
            raise MirrorError(f'无法确认账号 {profile} 的登录身份，请在该窗口检查登录。')
        for other in list(self.settings.profiles):
            if other == profile:
                continue
            try:
                peer_account = (await self.hub.backends[other].call('account/read', {'refreshToken': False})).get('account') or {}
            except MirrorError:
                continue
            peer_identity = peer_account.get('chatgptAccountId') or peer_account.get('id')
            if (email and email == (peer_account.get('email') or '').casefold()) or (identity and identity == peer_identity):
                raise MirrorError(f'账号 {profile} 和 {other} 登录了同一个 ChatGPT 账号。请在官方窗口选择另一个账号后重试。')
        if limits.get('ordinaryUsageAllowed') is False:
            raise MirrorError(f'账号 {profile} 的额度接口报告当前用量不可用。请查看该窗口的「用量」。')
        return identity or email

    def _refresh_profiles(self):
        if not self.settings.source_path:return
        fresh=type(self.settings).load(self.settings.source_path)
        if fresh.codex!=self.settings.codex or fresh.state_dir!=self.settings.state_dir:
            raise MirrorError('执行路径或运行目录已更改，请受控重启服务')
        for name,profile in self.settings.profiles.items():
            if name not in fresh.profiles or fresh.profiles[name]['home']!=profile['home']:
                raise MirrorError('运行期间不能替换或删除既有账号的登录目录')
        for name,profile in fresh.profiles.items():
            if name in self.settings.profiles:continue
            self.settings.profiles[name]=profile
            self.ready[name]=asyncio.Event();self.worker_locks[name]=asyncio.Lock()
            self.hub.backends[name]=DeferredBackend(self,name)
            self.hub.project_aliases[name]={};self.hub.project_local_ids[name]={}
            self.hub.history_exporter.roots.append(self.hub.history_exporter.canonical(profile['home']))

    def _write_state(self):
        self._write_runtime_file('token', self.token)
        self._publish_connections()

    def _write_runtime_file(self,name,value):
        target=self.settings.state_dir/name
        temporary=str(target)+'.tmp'
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            stream.write(value)
        os.replace(temporary,target)

    def _publish_connections(self):
        # Local connection status contains profile labels, not login identities.
        connected=sorted(peer.profile for peer in self.peers.values()
                         if peer.initialized and peer.profile in self.workers
                         and not self.workers[peer.profile].closed)
        self._write_runtime_file('runtime.json',json.dumps({
            'pid':os.getpid(),'port':self.port,'version':1,'connectedProfiles':connected,
            'projectIdRouting':1,
        }))

    async def _accept(self,reader,writer):
        peer=None
        try:
            raw=await asyncio.wait_for(reader.readline(),10)
            handshake=json.loads(raw)
            profile=handshake.get('profile')
            challenge=handshake.get('challenge')
            supplied=handshake.get('proof')
            if not isinstance(profile,str) or not isinstance(challenge,str) or not 32<=len(challenge)<=128 or not isinstance(supplied,str) or not secrets.compare_digest(supplied,proof(self.token,profile,challenge,'client')):
                raise MirrorError('Local mirror authentication failed',-32001)
            if profile not in self.settings.profiles:self._refresh_profiles()
            if profile not in self.settings.profiles:raise MirrorError('Unknown native mirror profile',-32602)
            await self._send_initial(writer,{'ready':True,'proof':proof(self.token,profile,challenge,'server')})
            handshake=json.loads(await asyncio.wait_for(reader.readline(),10))
            argv=handshake.get('argv')
            if not isinstance(argv,list) or not all(isinstance(a,str) for a in argv) or 'app-server' not in argv:
                raise MirrorError('Only native app-server invocation can use this adapter',-32602)
            env=handshake.get('env',{})
            if not isinstance(env,dict) or not all(isinstance(k,str) and isinstance(v,str) for k,v in env.items()):
                raise MirrorError('Invalid native environment',-32602)
            if any(p.profile==profile for p in self.peers.values()):
                raise MirrorError('This native profile already has a mirror connection; close it before reconnecting')
            peer=Peer(reader,writer,profile,env,argv)
            self.peers[peer.id]=peer
            async def send_event(message):
                await peer.send({**message, 'params': self._native_project_ids(
                    profile, message.get('method'), message.get('params'))}
                    if 'params' in message else message)
            self.hub.attach(peer.id,profile,send_event)
            while True:
                raw=await reader.readline()
                if not raw:break
                message=json.loads(raw)
                if not isinstance(message,dict):raise MirrorError('Unsupported JSON-RPC frame',-32600)
                if 'method' not in message:
                    future=peer.reverse.get(message.get('id'))
                    if future is not None and not future.done():
                        if 'error' in message:future.set_exception(MirrorError('Owning window rejected its server request'))
                        else:future.set_result(message.get('result'))
                    continue
                if len(peer.tasks)>=256:
                    await peer.send({'id':message.get('id'),'error':{'code':-32002,'message':'Too many pending native requests'}})
                    continue
                task=asyncio.create_task(self._dispatch(peer,message))
                peer.tasks.add(task);task.add_done_callback(peer.tasks.discard)
        except (ValueError,UnicodeError,MirrorError,asyncio.TimeoutError) as error:
            try:
                await (peer.send if peer else lambda v:self._send_initial(writer,v))({
                    'id':None,'error':{'code':getattr(error,'code',-32600),'message':str(error) if isinstance(error,MirrorError) else 'Invalid mirror handshake or frame'}})
            except (ConnectionError,BrokenPipeError):pass
        except (ConnectionError,BrokenPipeError):
            pass
        finally:
            if peer:
                self.hub.detach(peer.id);self.peers.pop(peer.id,None)
                self._publish_connections()
                for future in peer.reverse.values():
                    if not future.done():future.set_exception(MirrorError('Owning window disconnected'))
                for task in peer.tasks:task.cancel()
                if peer.tasks:await asyncio.gather(*peer.tasks,return_exceptions=True)
            writer.close()
            try:await writer.wait_closed()
            except (ConnectionError,BrokenPipeError):pass

    async def _send_initial(self,writer,value):
        writer.write((json.dumps(value)+'\n').encode());await writer.drain()

    async def _ensure_worker(self,peer,params):
        async with self.worker_locks[peer.profile]:
            catalog=self.catalog_workers.pop(peer.profile,None)
            if catalog is not None:await catalog.close()
            previous=self.workers.get(peer.profile)
            if previous is not None and previous.closed:
                await previous.close()
                self.workers.pop(peer.profile,None)
                self.ready[peer.profile].clear()
            if peer.profile not in self.workers:
                environment={k:v for k,v in os.environ.items() if k.upper() in BASE_ENV}
                environment.update(peer.env)
                for name in list(environment):
                    if name.upper().startswith('DESKMATE_') or name.upper() in AUTH_OVERRIDES:
                        environment.pop(name)
                environment['CODEX_HOME']=self.settings.profiles[peer.profile]['home']
                async def event(message):await self.hub.notify(peer.profile,message)
                async def request(message):return await self._reverse(peer.profile,message)
                async def disconnected():
                    self._publish_connections()
                    await self.hub.backend_disconnected(peer.profile)
                worker=self.worker_factory(peer.profile,[self.settings.codex,*peer.argv],env=environment,
                    on_event=event,on_request=request,on_disconnect=disconnected,
                    timeout=self.settings.request_timeout)
                self.workers[peer.profile]=worker
                try:
                    await worker.start(params)
                    await self.hub.backend_reconnected(peer.profile)
                    self.ready[peer.profile].set()
                except BaseException:
                    self.ready[peer.profile].set()
                    raise
            return self.workers[peer.profile].initialized

    async def _dispatch(self,peer,message):
        ident=message.get('id');method=message['method'];params=message.get('params') or {}
        try:
            if method=='initialize':
                result=await self._ensure_worker(peer,params)
                peer.initialized=True
                self._publish_connections()
            elif method=='initialized':return
            elif 'id' not in message:
                worker=self.workers.get(peer.profile)
                if worker:await worker.send(message)
                return
            else:
                result=await self.hub.request(peer.id,method,params)
                if self.observer is not None and method=='thread/list':
                    await self.observer.observe([r['id'] for r in result['data']])
                result=self._native_project_ids(peer.profile,method,result)
            if 'id' in message:await peer.send({'id':ident,'result':result})
        except MirrorError as error:
            detail = str(error)
            if 'already has an active writer' in detail.lower():
                detail = '原聊天仍由另一个窗口持有写入权。可在持有它的窗口继续，或等原任务停止后在接手窗口选择「分叉 → 创建聊天分支」。'
            if 'id' in message:await peer.send({'id':ident,'error':{'code':error.code,'message':detail}})
        except (OSError,ValueError,KeyError,TypeError):
            if 'id' in message:await peer.send({'id':ident,'error':{'code':-32603,'message':'Unsupported mirror/backend state; run the compatibility probe'}})

    async def _reverse(self,profile,message):
        peer=next((p for p in self.peers.values() if p.profile==profile),None)
        if peer is None:raise MirrorError('Owning native window is not connected')
        peer.counter+=1;ident=f'deskmate-server:{profile}:{peer.counter}'
        future=asyncio.get_running_loop().create_future();peer.reverse[ident]=future
        try:
            await peer.send({**message,'id':ident})
            return await future
        finally:peer.reverse.pop(ident,None)

    async def close(self):
        if self.server:self.server.close();await self.server.wait_closed()
        if self.observer:await self.observer.close()
        for peer in list(self.peers.values()):peer.writer.close()
        await asyncio.gather(*(w.close() for w in list(self.workers.values())+list(self.catalog_workers.values())),return_exceptions=True)

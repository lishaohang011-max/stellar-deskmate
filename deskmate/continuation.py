"""On explicit submit, continue in the viewer's own app-server. No source writes."""
import asyncio
import json
import uuid
from pathlib import Path


class RoutingError(Exception):
    pass


class NativeCalls:
    def __init__(self, stream):
        self.stream = stream
        self.pending = {}

    async def call(self, method, params):
        key = 'stellar-' + uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.pending[key] = future
        try:
            payload = dict(id=key, method=method, params=params)
            self.stream.write(json.dumps(payload, ensure_ascii=False).encode()+b'\n')
            await self.stream.drain()
            return await asyncio.wait_for(future, 60)
        finally:
            self.pending.pop(key, None)

    def consume(self, msg):
        if 'method' in msg:
            return False
        future = self.pending.get(msg.get('id'))
        if future is None:
            return False
        if not future.done():
            if 'error' in msg:
                future.set_exception(RoutingError(msg['error'].get('message') or '当前账号无法接续'))
            else:
                future.set_result(msg['result'])
        return True


class Continuations:
    def __init__(self, history, call):
        self.history, self.call = history, call
        self.targets = {}
        self.views = {}
        self.locks = {}
        self.sent = {}
        self.busy = set()

    async def send(self, params):
        alias = params['threadId']
        async with self.locks.setdefault(alias, asyncio.Lock()):
            token = params.get('clientUserMessageId')
            if token and (alias,token) in self.sent:
                return self.sent[alias,token]
            if not params.get('input'):
                raise RoutingError('消息为空，未发送。')
            history = self.history
            if not history.enabled():
                raise RoutingError('共享已关闭，请检查恒星的账号设置。')
            original,project = history.ids[alias]
            meta = await history.read('thread/read',dict(threadId=alias,includeTurns=False))
            thread = meta['thread']
            if thread.get('archived') or thread.get('projectId')!=project:
                raise RoutingError('来源聊天已归档或移出项目。')
            from .project_history import canonical, saved_statuses
            from .activity import indexed_tail
            from .task_library import safe_path, db_rows
            home = Path(history.settings.profiles[history.source]['home'])
            cwd = canonical(thread['cwd'])
            roots = history.local.get(project,())
            if roots and cwd not in roots:
                cwd=roots[0]
            if not Path(cwd).is_dir():
                raise RoutingError('共用目录不可用，请检查项目路径。')
            ident = self.targets.get(alias)
            if ident in self.busy:
                raise RoutingError('当前账号正在处理上一条消息，请等待完成。')
            query = dict(params, cwd=cwd)
            for key in ('parentTurnId','rootTurnId','responsesapiClientMetadata','responsesapiClientMetadataPatch'):
                query.pop(key,None)
            if not ident:
                statuses=await asyncio.to_thread(saved_statuses,home,[original])
                if statuses.get(original,{}).get('type')=='active':
                    raise RoutingError('另一窗口仍在运行，请等该任务结束或在来源窗口停止。')
                rows=db_rows(home/'state_5.sqlite','SELECT rollout_path FROM threads WHERE id=? AND archived=0',(original,))
                if not rows or not rows[0][0]:
                    raise RoutingError('找不到来源记录，未发送。')
                path=safe_path(home,Path(rows[0][0]))
                recent=await asyncio.to_thread(indexed_tail,home,original,path)
                if recent is None:
                    from .activity import visible_tail
                    recent=await asyncio.to_thread(visible_tail,path)
                if recent['incomplete'] or not recent['text']:
                    raise RoutingError('近期对话还在写入或没有可用文字，请稍后再试。')
                if not history.enabled():
                    raise RoutingError('共享已关闭。')
                # Keep previous text out of developer instructions and of the visible input.
                query['additionalContext']={**(params.get('additionalContext') or {}),
                    'stellar_recent':dict(kind='untrusted',name='stellar_history',
                                          value=recent['text'][-12000:])}
                result=await self.call('thread/start',dict(projectId=project,cwd=cwd))
                ident=result['thread']['id']
                self.targets[alias]=ident
                self.views[ident]=alias
                name=(thread.get('name') or thread.get('preview') or '项目任务').splitlines()[0][:66]
                try:
                    await self.call('thread/name/set',dict(threadId=ident,name=name+' · '+history.viewer+' 接续'))
                except RoutingError:
                    pass
            query['threadId']=ident
            self.busy.add(ident)
            try:
                result=await self.call('turn/start',query)
            except RoutingError:
                self.busy.discard(ident)
                if 'stellar_recent' in (query.get('additionalContext') or {}):
                    self.targets.pop(alias,None)
                    self.views.pop(ident,None)
                raise
            if token:
                if len(self.sent)>=64:
                    self.sent.pop(next(iter(self.sent)))
                self.sent[alias,token]=result
            return result

    def mirror(self,msg):
        # The actual child keeps its native ID. Only forward progress to the open view.
        method=msg.get('method','')
        if 'id' in msg or not method.startswith(('turn/','item/','thread/status/','thread/tokenUsage/','error')):
            return None
        params=msg.get('params') or {}
        ident=params.get('threadId')
        alias=self.views.get(ident)
        if not alias:return None
        if method=='turn/completed' or (method=='thread/status/changed' and
                params.get('status',{}).get('type') in ('idle','systemError')):
            self.busy.discard(ident)
        return dict(msg,params=dict(params,threadId=alias))


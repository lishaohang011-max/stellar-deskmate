"""One real app-server subprocess per profile, with isolated JSON-RPC IDs."""
from __future__ import annotations

import asyncio
import inspect
import json
import subprocess

from .hub import MirrorError

MAX_LINE=64*1024*1024


async def invoke(callback,*args):
    result=callback(*args)
    if inspect.isawaitable(result):return await result
    return result


class Worker:
    def __init__(self,profile,command,*,env=None,on_event,on_request,on_disconnect,timeout=60):
        self.profile=profile;self.command=list(command);self.env=env
        self.on_event=on_event;self.on_request=on_request;self.on_disconnect=on_disconnect
        self.timeout=timeout;self.process=None;self.reader_task=None
        self.pending={};self.counter=0;self.write_lock=asyncio.Lock()
        self.start_lock=asyncio.Lock();self.ready=asyncio.Event();self.initialized=None
        self.reverse_tasks=set();self.closed=False

    async def start(self,params):
        async with self.start_lock:
            if self.initialized is not None:return self.initialized
            if self.closed:raise MirrorError('This account backend has disconnected')
            self.process=await asyncio.create_subprocess_exec(*self.command,env=self.env,
                stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,limit=MAX_LINE,
                **({'creationflags':subprocess.CREATE_NO_WINDOW} if __import__('os').name=='nt' else {}))
            self.reader_task=asyncio.create_task(self._read())
            try:
                self.initialized=await self._request('initialize',params)
                await self.send({'method':'initialized'})
                self.ready.set()
                return self.initialized
            except BaseException:
                await self.close()
                raise

    async def send(self,message):
        if self.closed or self.process is None or self.process.stdin.is_closing():
            raise MirrorError(f'Account backend {self.profile} is unavailable')
        payload=(json.dumps(message,separators=(',',':'),ensure_ascii=False)+'\n').encode('utf-8')
        if len(payload)>MAX_LINE:raise MirrorError('JSON-RPC frame exceeds supported size',-32600)
        async with self.write_lock:
            try:
                self.process.stdin.write(payload)
                await self.process.stdin.drain()
            except (BrokenPipeError,ConnectionError):
                raise MirrorError(f'Account backend {self.profile} disconnected') from None

    async def _request(self,method,params):
        self.counter+=1
        ident=f'deskmate:{self.profile}:{self.counter}'
        future=asyncio.get_running_loop().create_future()
        self.pending[ident]=future
        try:
            await self.send({'id':ident,'method':method,'params':params})
            return await asyncio.wait_for(future,self.timeout)
        except asyncio.TimeoutError:
            raise MirrorError(f'Account backend {self.profile} request timed out',-32002) from None
        finally:
            self.pending.pop(ident,None)

    async def call(self,method,params):
        if self.closed:raise MirrorError(f'Account backend {self.profile} disconnected')
        try:await asyncio.wait_for(self.ready.wait(),self.timeout)
        except asyncio.TimeoutError:
            raise MirrorError(f'Open the {self.profile} native mirror window before loading the shared catalog',-32002) from None
        return await self._request(method,params)

    async def _reverse(self,message):
        try:
            result=await invoke(self.on_request,message)
            response={'id':message['id'],'result':result}
        except Exception:
            # Do not approve by default, replay to another account, or log request payloads.
            response={'id':message['id'],'error':{'code':-32001,'message':'The owning window could not answer this request'}}
        try:await self.send(response)
        except MirrorError:pass

    async def _read(self):
        try:
            while True:
                raw=await self.process.stdout.readline()
                if not raw:break
                message=json.loads(raw)
                if not isinstance(message,dict):raise ValueError('unsupported frame')
                if 'method' in message:
                    if 'id' in message:
                        task=asyncio.create_task(self._reverse(message))
                        self.reverse_tasks.add(task);task.add_done_callback(self.reverse_tasks.discard)
                    else:await invoke(self.on_event,message)
                elif 'id' in message:
                    future=self.pending.get(message['id'])
                    if future is None or future.done():continue
                    if 'error' in message:
                        error=message['error']
                        future.set_exception(MirrorError(error.get('message','Backend request failed'),error.get('code',-32603)))
                    else:future.set_result(message.get('result'))
        except (ValueError,UnicodeError,ConnectionError,asyncio.LimitOverrunError):
            pass
        finally:
            was_closed=self.closed
            self.closed=True;self.ready.set()
            for future in list(self.pending.values()):
                if not future.done():future.set_exception(MirrorError(f'Account backend {self.profile} disconnected'))
            if not was_closed:await invoke(self.on_disconnect)

    async def close(self):
        self.closed=True;self.ready.set()
        for task in self.reverse_tasks:task.cancel()
        if self.reverse_tasks:await asyncio.gather(*self.reverse_tasks,return_exceptions=True)
        if self.process is not None and self.process.returncode is None:
            # EOF lets app-server release its own child processes and SQLite handles.
            if self.process.stdin:
                self.process.stdin.close()
            try:
                await asyncio.wait_for(self.process.wait(), 2)
            except asyncio.TimeoutError:
                try:
                    self.process.terminate()
                except ProcessLookupError:
                    pass
                await self.process.wait()
        if self.reader_task is not None and self.reader_task is not asyncio.current_task():
            await asyncio.gather(self.reader_task,return_exceptions=True)

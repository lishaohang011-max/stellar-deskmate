"""Status-only native IPC adapter. Conversation bodies stay in the desktop IPC."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess


class NativeObserver:
    def __init__(self,hub):
        self.hub=hub;self.process=None;self.reader=None;self.observed=[]

    async def start(self):
        node=shutil.which('node')
        if os.name!='nt' or node is None:return False
        script=Path(__file__).resolve().parent.parent/'native'/'status-adapter.cjs'
        self.process=await asyncio.create_subprocess_exec(node,str(script),
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        self.reader=asyncio.create_task(self._read())
        return True

    async def observe(self,ids):
        if self.process is None or self.process.returncode is not None:return
        # Keep only a bounded metadata observation set; never cache transcripts.
        self.observed=list(dict.fromkeys([*ids,*self.observed]))[:128]
        self.process.stdin.write((json.dumps({'observe':self.observed})+'\n').encode())
        await self.process.stdin.drain()

    async def _read(self):
        while True:
            raw=await self.process.stdout.readline()
            if not raw:return
            try:
                observation=json.loads(raw)
                await self.hub.external_status(observation['threadId'],observation['status'])
            except (ValueError,KeyError,TypeError):
                continue

    async def close(self):
        if self.process is None:return
        if self.process.stdin and not self.process.stdin.is_closing():self.process.stdin.close()
        try:await asyncio.wait_for(self.process.wait(),3)
        except asyncio.TimeoutError:
            self.process.terminate();await self.process.wait()
        if self.reader:await asyncio.gather(self.reader,return_exceptions=True)

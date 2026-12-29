import asyncio
import copy
import tempfile
import unittest
from pathlib import Path

from deskmate.hub import Hub, MirrorError


class Backend:
    def __init__(self, name):
        self.name=name; self.calls=[]; self.active=False; self.signed_in=True
        self.rows=[] if name=='B' else [{'id':'source','cwd':r'C:\same-project','path':r'C:\A\sessions\source.jsonl','status':{'type':'idle'},'name':'Original'}]
    async def call(self,method,params):
        self.calls.append((method,copy.deepcopy(params)))
        if method=='thread/list':return {'data':copy.deepcopy(self.rows),'nextCursor':None}
        if method=='project/list':return {'data':[],'nextCursor':None}
        if method=='thread/read':
            row=copy.deepcopy(next(r for r in self.rows if r['id']==params['threadId']))
            row['status']={'type':'active' if self.active else 'idle'}
            return {'thread':row}
        if method=='account/read':return {'account':{'type':'chatgpt','email':self.name+'@example.test'} if self.signed_in else None}
        if method=='account/rateLimits/read':return {'accountId':self.name,'ordinaryUsageAllowed':True,'rateLimits':{'primary':{'usedPercent':20}}}
        if method=='thread/fork':
            await asyncio.sleep(0.01)
            row={'id':'continued-'+self.name,'cwd':params['cwd'],'status':{'type':'idle'},'name':'Original'}
            self.rows.append(row)
            return {'thread':copy.deepcopy(row),'model':'test'}
        return {'ok':True}


class HandoffTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.a,self.b=Backend('A'),Backend('B')
        self.hub=Hub({'A':self.a,'B':self.b},handoff_path=Path(self.tmp.name)/'handoffs.sqlite3')
        self.hub.attach('a','A',lambda e:None); self.hub.attach('b','B',lambda e:None)
        await self.hub.request('a','thread/list',{})

    async def take(self):return await self.hub.request('b','thread/fork',{'threadId':'source'})

    async def test_native_fork_uses_target_identity_and_original_directory(self):
        result=await self.take()
        self.assertEqual(result['thread']['id'],'continued-B')
        call=next(p for m,p in self.b.calls if m=='thread/fork')
        self.assertEqual(call['cwd'],r'C:\same-project')
        self.assertEqual(call['path'],r'C:\A\sessions\source.jsonl')
        self.assertTrue(call['deferGoalContinuation'])
        self.assertFalse(any(m=='thread/fork' for m,p in self.a.calls))
        await self.hub.request('b','turn/start',{'threadId':'continued-B','input':[]})
        self.assertEqual(self.b.calls[-1][0],'turn/start')
        self.assertFalse(any(m=='turn/start' for m,p in self.a.calls))
        with self.assertRaisesRegex(MirrorError,'continued-B'):
            await self.hub.request('a','turn/start',{'threadId':'source','input':[]})
        self.assertEqual((await self.hub.request('a','thread/read',{'threadId':'source'}))['thread']['id'],'source')

    async def test_active_source_and_external_active_observation_both_block(self):
        self.a.active=True
        with self.assertRaisesRegex(MirrorError,'running'):await self.take()
        self.a.active=False
        await self.hub.external_status('source',{'type':'active','activeFlags':[]})
        with self.assertRaisesRegex(MirrorError,'running'):await self.take()
        self.assertFalse(any(m=='thread/fork' for m,p in self.b.calls))

    async def test_missing_target_login_never_falls_back_to_a(self):
        self.b.signed_in=False
        with self.assertRaisesRegex(MirrorError,'Sign in'):await self.take()
        self.assertFalse(any(m=='thread/fork' for m,p in self.b.calls+self.a.calls))

    async def test_same_login_cannot_take_over(self):
        self.b.name = self.a.name
        with self.assertRaisesRegex(MirrorError, 'same ChatGPT account'):
            await self.take()
        self.assertIsNone(self.hub.handoffs.get('source'))
        self.assertFalse(any(m == 'thread/fork' for m, p in self.b.calls))

    async def test_double_click_creates_only_one_continuation(self):
        x,y=await asyncio.gather(self.take(),self.take())
        self.assertEqual(x['thread']['id'],y['thread']['id'])
        self.assertEqual(sum(m=='thread/fork' for m,p in self.b.calls),1)

    async def test_restart_preserves_source_write_fence(self):
        await self.take()
        restarted=Hub({'A':self.a,'B':self.b},handoff_path=Path(self.tmp.name)/'handoffs.sqlite3')
        restarted.attach('a','A',lambda e:None)
        await restarted.request('a','thread/list',{})
        with self.assertRaisesRegex(MirrorError,'continued-B'):
            await restarted.request('a','turn/start',{'threadId':'source','input':[]})

    async def test_source_quota_exhaustion_does_not_route_continuation_back_to_source(self):
        original=self.a.call
        async def exhausted(method,params):
            if method=='turn/start':raise MirrorError('usageLimitExceeded')
            return await original(method,params)
        self.a.call=exhausted
        with self.assertRaisesRegex(MirrorError,'usageLimitExceeded'):
            await self.hub.request('a','turn/start',{'threadId':'source'})
        await self.take()
        await self.hub.request('b','turn/start',{'threadId':'continued-B'})
        self.assertEqual(self.b.calls[-1][0],'turn/start')

    async def test_invalid_login_is_distinct_and_does_not_reserve_or_use_source(self):
        original=self.b.call
        async def invalid(method,params):
            if method=='account/read':raise MirrorError('unauthorized: login token cannot refresh')
            return await original(method,params)
        self.b.call=invalid
        with self.assertRaisesRegex(MirrorError,'unauthorized'):await self.take()
        self.assertIsNone(self.hub.handoffs.get('source'))
        self.assertFalse(any(m=='thread/fork' for m,p in self.a.calls+self.b.calls))

    async def test_uncertain_fork_result_blocks_retry_and_original_writes(self):
        original=self.b.call
        async def lost(method,params):
            if method=='thread/fork':
                self.b.calls.append((method,dict(params)))
                raise MirrorError('request timed out')
            return await original(method,params)
        self.b.call=lost
        with self.assertRaisesRegex(MirrorError,'timed out'):await self.take()
        with self.assertRaisesRegex(MirrorError,'reserved'):await self.take()
        with self.assertRaisesRegex(MirrorError,'read-only'):
            await self.hub.request('a','turn/start',{'threadId':'source'})
        self.assertEqual(sum(m=='thread/fork' for m,p in self.b.calls),1)


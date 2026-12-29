import asyncio
import json
import secrets
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock
from types import SimpleNamespace

from deskmate.config import Settings
from deskmate.server import Service
from deskmate.worker import Worker
from deskmate.wire import proof


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_project_catalog_and_thread_assignment_use_window_local_id(self):
        a={'id':'pa','name':'Shared','roots':[{'path':r'C:\same'}]}
        b={**a,'id':'pb'}
        async def catalog(profile,method,params):
            if method=='project/list':
                return {'data':[a if profile=='A' else b],'nextCursor':None}
            return {'data':[{'id':'ta','projectId':'pa'}] if profile=='A' else [],'nextCursor':None}
        self.service._catalog_call=catalog
        from unittest.mock import patch
        with patch.object(self.service, '_ensure_worker', AsyncMock(return_value={})):
            r,w,_=await self.connect('B')
            await self.rpc(r,w,1,'initialize',{})
            projects=await self.rpc(r,w,2,'project/list',{})
            threads=await self.rpc(r,w,3,'thread/list',{'projectId':'pb'})
        self.assertEqual(projects['result']['data'][0]['id'],'pb')
        self.assertEqual(threads['result']['data'][0]['projectId'],'pb')

    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.base=Path(self.tmp.name)
        self.settings=Settings.from_dict({
            'codex':sys.executable,'stateDir':str(self.base/'state'),
            'profiles':{'A':{'home':str(self.base/'A')},'B':{'home':str(self.base/'B')}},
            'port':0,'requestTimeout':4,
        })
        def factory(name,command,**kwargs):
            return Worker(name,[sys.executable,str(Path(__file__).with_name('fake_backend.py'))],**kwargs)
        self.service=Service(self.settings,worker_factory=factory)
        await self.service.start()
        self.streams=[]

    async def asyncTearDown(self):
        for reader,writer in self.streams:
            writer.close();await writer.wait_closed()
        await self.service.close()
        self.tmp.cleanup()

    async def connect(self,profile,token=None,env=None):
        r,w=await asyncio.open_connection('127.0.0.1',self.service.port)
        self.streams.append((r,w))
        secret=token or self.service.token;challenge=secrets.token_hex(24)
        w.write((json.dumps({'profile':profile,'challenge':challenge,
                            'proof':proof(secret,profile,challenge,'client')})+'\n').encode())
        await w.drain()
        ack=json.loads(await r.readline())
        if ack.get('ready'):
            self.assertEqual(ack['proof'],proof(secret,profile,challenge,'server'))
            w.write((json.dumps({'argv':['app-server'],'env':env or {}})+'\n').encode());await w.drain()
        return r,w,ack

    async def rpc(self,r,w,ident,method,params):
        w.write((json.dumps({'id':ident,'method':method,'params':params})+'\n').encode());await w.drain()
        return json.loads(await asyncio.wait_for(r.readline(),5))

    async def test_rejects_unauthenticated_client_before_backend_starts(self):
        r,w,response=await self.connect('A','wrong-token')
        self.assertIn('error',response)
        self.assertFalse(self.service.workers)

    async def test_rejects_unknown_profile(self):
        r,w,response=await self.connect('not-an-account')
        self.assertIn('error',response)

    async def test_two_clients_keep_same_request_id_and_separate_accounts(self):
        ra,wa,_=await self.connect('A');rb,wb,_=await self.connect('B')
        init={'clientInfo':{'name':'test','version':'0'}}
        await self.rpc(ra,wa,1,'initialize',init);await self.rpc(rb,wb,1,'initialize',init)
        a,b=await asyncio.gather(self.rpc(ra,wa,2,'account/read',{}),self.rpc(rb,wb,2,'account/read',{}))
        self.assertEqual(a['id'],2);self.assertEqual(b['id'],2)
        self.assertNotEqual(a['result'],b['result'])
        self.assertEqual(a['result']['account']['home'],str(self.base/'A'))
        self.assertEqual(b['result']['account']['home'],str(self.base/'B'))

    async def test_login_provider_secrets_are_not_inherited_from_launcher(self):
        injected={'OPENAI_API_KEY':'foreign-key','CODEX_ACCESS_TOKEN':'foreign-token','CODEX_API_KEY':'foreign-code-key',
                  'OPENAI_IDENTITY_TOKEN_FILE':'foreign-file','CODEX_SQLITE_HOME':'foreign-store'}
        r,w,_=await self.connect('B',env=injected)
        await self.rpc(r,w,1,'initialize',{'clientInfo':{'name':'test','version':'0'}})
        actual=self.service.workers['B'].env
        self.assertFalse(set(injected)&set(actual))
        self.assertEqual(actual['CODEX_HOME'],str(self.base/'B'))

    async def test_execution_uses_local_quota_and_distinguishes_duplicate_and_expired_login(self):
        from deskmate.hub import MirrorError
        target = SimpleNamespace(call=AsyncMock())
        other = SimpleNamespace(call=AsyncMock(return_value={'account': {'email': 'b@example.test'}}))
        self.service.workers['A'] = target
        self.service.hub.backends['B'] = other
        try:
            account = {'account': {'type': 'chatgpt', 'email': 'a@example.test'}}
            target.call.side_effect = [account, {'ordinaryUsageAllowed': True}]
            await self.service._verify_execution_login('A')
            other.call.assert_awaited_once_with('account/read', {'refreshToken': False})
            target.call.side_effect = [account, {'ordinaryUsageAllowed': False}]
            with self.assertRaisesRegex(MirrorError, '账号 A.*额度'):
                await self.service._verify_execution_login('A')
            target.call.side_effect = [account, MirrorError('401 unauthorized')]
            with self.assertRaisesRegex(MirrorError, '重新登录'):
                await self.service._verify_execution_login('A')
            other.call.return_value = account
            target.call.side_effect = [account, {'ordinaryUsageAllowed': True}]
            with self.assertRaisesRegex(MirrorError, '同一个 ChatGPT 账号'):
                await self.service._verify_execution_login('A')
        finally:
            self.service.workers.pop('A')

    async def test_dead_backend_reconnect_creates_fresh_worker_without_replaying_turn(self):
        r,w,_=await self.connect('A')
        init={'clientInfo':{'name':'test','version':'0'}}
        await self.rpc(r,w,1,'initialize',init)
        original=self.service.workers['A'];await original.close()
        w.close();await w.wait_closed();await asyncio.sleep(.05)
        r,w,_=await self.connect('A');result=await self.rpc(r,w,2,'initialize',init)
        self.assertNotIn('error',result)
        self.assertIsNot(self.service.workers['A'],original)
        self.assertFalse(self.service.workers['A'].closed)

    async def test_only_b_window_can_read_catalog_without_opening_a_window(self):
        r,w,_=await self.connect('B')
        await self.rpc(r,w,1,'initialize',{'clientInfo':{'name':'test','version':'0'}})
        result=await self.rpc(r,w,2,'thread/list',{})
        self.assertNotIn('error',result)
        self.assertEqual(result['result']['data'],[])
        self.assertNotIn('A',self.service.workers)
        self.assertIn('A',self.service.catalog_workers)
        with self.assertRaises(Exception):
            await self.service.hub.backends['A'].call('turn/start',{'threadId':'offline'})

    async def test_opening_a_releases_its_read_only_catalog_worker(self):
        await self.service._catalog_call('A','account/read',{})
        catalog=self.service.catalog_workers['A']
        r,w,_=await self.connect('A')
        await self.rpc(r,w,1,'initialize',{'clientInfo':{'name':'test','version':'0'}})
        self.assertTrue(catalog.closed)
        self.assertNotIn('A',self.service.catalog_workers)

    async def test_offline_resume_is_read_only_history_without_loading_a_writer(self):
        result=await self.service.hub.backends['A'].call('thread/resume',{'threadId':'saved-a','initialTurnsPage':{'limit':20}})
        self.assertEqual(result['thread']['id'],'saved-a')
        self.assertFalse(result['thread']['canAcceptDirectInput'])
        self.assertEqual(result['sandbox']['type'],'readOnly')
        self.assertIn('initialTurnsPage',result)
        self.assertNotIn('A',self.service.workers)
        loaded=await self.service.catalog_workers['A'].call('thread/loaded/list',{})
        self.assertEqual(loaded['data'],[])

    async def test_new_account_can_connect_without_restarting_running_accounts(self):
        config=self.base/'config.json'
        value={'codex':sys.executable,'stateDir':str(self.settings.state_dir),
               'profiles':self.settings.profiles,'requestTimeout':4}
        config.write_text(json.dumps(value),encoding='utf-8')
        object.__setattr__(self.settings,'source_path',config)
        r,w,_=await self.connect('B')
        await self.rpc(r,w,1,'initialize',{'clientInfo':{'name':'test','version':'0'}})
        original=self.service.workers['B']
        value['profiles']={**value['profiles'],'C':{'home':str(self.base/'C')}}
        config.write_text(json.dumps(value),encoding='utf-8')
        r,w,ack=await self.connect('C')
        self.assertTrue(ack.get('ready'))
        result=await self.rpc(r,w,1,'initialize',{'clientInfo':{'name':'test','version':'0'}})
        self.assertNotIn('error',result)
        self.assertIs(self.service.workers['B'],original)


class ConfigTests(unittest.TestCase):
    def test_rejects_shared_auth_home(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                Settings.from_dict({'codex':sys.executable,'stateDir':directory,
                    'profiles':{'A':{'home':directory},'B':{'home':directory}}})

    def test_rejects_network_listener(self):
        with self.assertRaises(ValueError):
            Settings.from_dict({'codex':sys.executable,'stateDir':'x','host':'0.0.0.0',
                'profiles':{'A':{'home':'a'},'B':{'home':'b'}}})

    def test_rejects_credentials_in_configuration(self):
        with self.assertRaises(ValueError):
            Settings.from_dict({'codex':sys.executable,'stateDir':'x','token':'do-not-store',
                'profiles':{'A':{'home':'a'},'B':{'home':'b'}}})

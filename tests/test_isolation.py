"""Offline regression tests. Never launch the installed apps or spend quota."""
import asyncio
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from deskmate.cli import wait_until_idle
from deskmate.config import Settings
from deskmate.manager import login_summary, validate_launch, check_login


class LaunchTests(unittest.TestCase):
    def test_same_quota_id_even_with_two_emails(self):
        rows = [dict(status='登录已验证', email=email, accountId='shared') for email in ['first', 'second']]
        states = login_summary(['A', 'B'], rows)
        self.assertEqual(states, {'A': '重复登录', 'B': '重复登录'})
        with self.assertRaises(ValueError):
            validate_launch(states, ['A', 'B'])

    def test_different_identities_allowed(self):
        rows = [dict(status='登录已验证', email=k, accountId=k) for k in 'AB']
        validate_launch(login_summary(['A', 'B'], rows), ['A', 'B'])

    def test_unverified_cannot_start_batch(self):
        for status in ['待登录','需重新登录','额度用完','暂无法核验','重复登录']:
            states = {'A':'登录已验证','B':status}
            with self.assertRaises(ValueError):
                validate_launch(states, ['A','B'])
            validate_launch(states, ['B'], login_only=True)
            with self.assertRaises(ValueError):
                validate_launch(states, ['A','B'], login_only=True)

    def test_hidden_identity_and_failure(self):
        states = login_summary(['A','B'], [dict(status='登录已验证', accountId='private'), OSError()])
        self.assertEqual(states, {'A':'登录已验证','B':'暂无法核验'})

    def test_deny_duplicate_data_path(self):
        with self.assertRaisesRegex(ValueError, 'electronData'):
            Settings.from_dict(dict(codex=sys.executable, stateDir='runtime', profiles={
                'A':dict(home='A',electronData='windows'),
                'B':dict(home='B',electronData='other/../windows')}))


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_quota_identity_is_not_verified(self):
        class Fake:
            def __init__(self, *args, **kwargs):
                assert kwargs['env']['CODEX_HOME'] == '.'
                assert 'OPENAI_API_KEY' not in kwargs['env']
            async def start(self, params): pass
            async def call(self, method, params):
                return {'account':{'type':'chatgpt','email':'test'}} if method=='account/read' else {}
            async def close(self): pass
        with patch('deskmate.manager.Worker', Fake), patch.dict('os.environ', OPENAI_API_KEY='placeholder'):
            result = await check_login(SimpleNamespace(profiles={'B':{'home':'.'}},codex='fake'), 'B')
        self.assertEqual(result['status'], '暂无法核验')

    async def test_idle_broker_keeps_active_task_and_peer(self):
        svc = SimpleNamespace(peers={'A':1}, workers={}, hub=SimpleNamespace(statuses={}))
        task = asyncio.create_task(wait_until_idle(svc, grace=.01, interval=.002))
        await asyncio.sleep(.04)
        self.assertFalse(task.done())
        svc.peers.clear()
        svc.hub.statuses['t'] = {'type':'active'}
        await asyncio.sleep(.04)
        self.assertFalse(task.done())
        svc.hub.statuses.clear()
        await asyncio.wait_for(task, 1)

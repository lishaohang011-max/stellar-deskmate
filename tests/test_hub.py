import asyncio
import copy
import unittest

from deskmate.hub import Hub, MirrorError


class FakeBackend:
    def __init__(self, threads=(), projects=()):
        self.threads = list(threads)
        self.projects = list(projects)
        self.calls = []

    async def call(self, method, params):
        self.calls.append((method, copy.deepcopy(params)))
        if method in ('thread/list', 'thread/search'):
            return {'data': copy.deepcopy(self.threads), 'nextCursor': None,
                    'readStates': {t['id']: {'revision': t['id']} for t in self.threads}}
        if method == 'project/list':
            return {'data': copy.deepcopy(self.projects), 'nextCursor': None}
        if method in ('thread/read', 'thread/resume'):
            return {'thread': copy.deepcopy(next(t for t in self.threads if t['id'] == params['threadId']))}
        if method == 'account/read':
            return {'account': {'id': id(self)}}
        if method == 'thread/loaded/list':
            return {'data': [t['id'] for t in self.threads], 'nextCursor': None}
        return {'ok': True}


def thread(ident, updated):
    return {'id': ident, 'name': ident, 'createdAt': updated, 'updatedAt': updated,
            'status': {'type': 'idle'}}


class HubTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.a = FakeBackend([thread('a', 2)], [{'id':'pa','position':2,'name':'A'}])
        self.b = FakeBackend([thread('b', 3)], [{'id':'pb','position':1,'name':'B'}])
        self.events_a, self.events_b = [], []
        self.hub = Hub({'A': self.a, 'B': self.b})
        self.hub.attach('client-a', 'A', self.events_a.append)
        self.hub.attach('client-b', 'B', self.events_b.append)

    async def test_catalog_identical_and_recency_sorted(self):
        a = await self.hub.request('client-a','thread/list',{'sortKey':'updated_at'})
        b = await self.hub.request('client-b','thread/list',{'sortKey':'updated_at'})
        self.assertEqual(a['data'], b['data'])
        self.assertEqual([t['id'] for t in a['data']], ['b','a'])

    async def test_projects_and_loaded_threads_are_shared(self):
        a = await self.hub.request('client-a','project/list',{})
        b = await self.hub.request('client-b','project/list',{})
        self.assertEqual(a,b)
        self.assertEqual([p['id'] for p in a['data']],['pb','pa'])
        loaded = await self.hub.request('client-b','thread/loaded/list',{})
        self.assertEqual(set(loaded['data']),{'a','b'})

    async def test_forward_pagination_without_loss_or_duplicate(self):
        first=await self.hub.request('client-a','thread/list',{'limit':1})
        second=await self.hub.request('client-b','thread/list',{'limit':1,'cursor':first['nextCursor']})
        self.assertEqual([x['id'] for x in first['data']+second['data']],['b','a'])
        self.assertIsNone(second['nextCursor'])

    async def test_cursor_cannot_change_query(self):
        first=await self.hub.request('client-a','thread/list',{'limit':1})
        with self.assertRaises(MirrorError):
            await self.hub.request('client-b','thread/list',{'cursor':first['nextCursor'],'cwd':'other'})

    async def test_unknown_cursor_is_rejected(self):
        with self.assertRaises(MirrorError):
            await self.hub.request('client-b','thread/list',{'cursor':'forged'})

    async def test_account_identity_is_not_merged(self):
        a=await self.hub.request('client-a','account/read',{})
        b=await self.hub.request('client-b','account/read',{})
        self.assertNotEqual(a,b)

    async def test_other_account_reads_original_thread(self):
        await self.hub.request('client-a','thread/list',{})
        result=await self.hub.request('client-b','thread/read',{'threadId':'a'})
        self.assertEqual(result['thread']['id'],'a')
        self.assertEqual(self.a.calls[-1][0],'thread/read')

    async def test_observer_resume_cannot_override_owner_settings(self):
        await self.hub.request('client-a','thread/list',{})
        await self.hub.request('client-b','thread/resume',{
            'threadId':'a','model':'other','config':{'secret':'do not forward'},
            'approvalPolicy':'never','excludeTurns':True})
        self.assertEqual(self.a.calls[-1],('thread/resume',{'threadId':'a','excludeTurns':True}))

    async def test_observer_cannot_start_second_model_turn(self):
        await self.hub.request('client-a','thread/list',{})
        before=len(self.a.calls)
        with self.assertRaises(MirrorError):
            await self.hub.request('client-b','turn/start',{'threadId':'a','input':[]})
        self.assertEqual(before,len(self.a.calls))

    async def test_viewing_an_owned_thread_does_not_resume_its_writer(self):
        async def view_history(params):
            return await self.a.call('thread/read', {'threadId': params['threadId']})
        self.a.view_history = view_history
        await self.hub.request('client-a', 'thread/list', {})
        await self.hub.request('client-b', 'thread/resume', {'threadId': 'a'})
        self.assertEqual(self.a.calls[-1][0], 'thread/read')
        self.assertFalse(any(method == 'thread/resume' for method, _ in self.a.calls))

    async def test_ownership_is_checked_before_quota_and_only_owner_is_verified(self):
        verified = []
        async def verify(profile):
            verified.append(profile)
        self.hub.verify_execution_login = verify
        await self.hub.request('client-a', 'thread/list', {})
        with self.assertRaisesRegex(MirrorError, '使用当前账号额度'):
            await self.hub.request('client-b', 'turn/start', {'threadId': 'a'})
        self.assertEqual(verified, [])
        await self.hub.request('client-a', 'turn/start', {'threadId': 'a'})
        self.assertEqual(verified, ['A'])
        self.assertEqual(self.a.calls[-1][0], 'turn/start')
        await self.hub.request('client-b', 'turn/addUserMessage', {'threadId': 'b'})
        self.assertEqual(verified, ['A','B'])
        self.assertEqual(self.b.calls[-1][0], 'turn/addUserMessage')

    async def test_unknown_thread_never_falls_back_to_wrong_account(self):
        with self.assertRaises(MirrorError):
            await self.hub.request('client-b','turn/start',{'threadId':'unknown'})

    async def test_running_and_terminal_status_identical_without_extra_turn(self):
        event={'method':'thread/status/changed','params':{'threadId':'a','status':{'type':'active','activeFlags':[]}}}
        await self.hub.notify('A',event)
        self.assertEqual(self.events_a,self.events_b)
        self.assertFalse(self.a.calls or self.b.calls)
        page=await self.hub.request('client-b','thread/list',{})
        self.assertEqual(next(t for t in page['data'] if t['id']=='a')['status']['type'],'active')
        await self.hub.notify('A',{'method':'thread/status/changed','params':{'threadId':'a','status':{'type':'idle'}}})
        self.assertEqual(self.events_a,self.events_b)

    async def test_account_update_does_not_switch_other_window(self):
        await self.hub.notify('A',{'method':'account/updated','params':{'authMode':'chatgpt'}})
        self.assertEqual(len(self.events_a),1)
        self.assertEqual(self.events_b,[])

    async def test_approval_is_not_a_broadcast_notification(self):
        with self.assertRaises(MirrorError):
            await self.hub.notify('A',{'id':7,'method':'item/commandExecution/requestApproval','params':{}})

    async def test_backend_disconnect_is_error_not_completion(self):
        await self.hub.request('client-a','thread/list',{})
        await self.hub.backend_disconnected('A')
        self.assertEqual(self.events_b[-1]['params']['status']['type'],'systemError')
        self.assertFalse(any(e['method']=='turn/completed' for e in self.events_b))

    async def test_ambiguous_thread_id_is_rejected(self):
        self.b.threads=[thread('a',7)]
        with self.assertRaises(MirrorError):
            await self.hub.request('client-a','thread/list',{})

    async def test_new_thread_owned_by_creating_account(self):
        async def create(method,params):
            self.assertEqual(method,'thread/start')
            return {'thread':thread('new-b',5)}
        self.b.call=create
        await self.hub.request('client-b','thread/start',{})
        with self.assertRaises(MirrorError):
            await self.hub.request('client-a','turn/start',{'threadId':'new-b'})

    async def test_observer_unsubscribe_never_unloads_owner(self):
        await self.hub.request('client-a','thread/list',{})
        before=len(self.a.calls)
        response=await self.hub.request('client-b','thread/unsubscribe',{'threadId':'a'})
        self.assertEqual(response['status'],'notSubscribed')
        self.assertEqual(before,len(self.a.calls))

    async def test_backend_failure_never_returns_partial_catalog(self):
        async def fail(method,params):
            raise MirrorError('offline')
        self.b.call=fail
        with self.assertRaises(MirrorError):
            await self.hub.request('client-a','thread/list',{})

    async def test_external_native_status_updates_both_windows(self):
        await self.hub.request('client-a','thread/list',{})
        await self.hub.external_status('a',{'type':'active','activeFlags':[]})
        self.assertEqual(self.events_a,self.events_b)
        page=await self.hub.request('client-b','thread/list',{})
        self.assertEqual(next(t for t in page['data'] if t['id']=='a')['status']['type'],'active')

    async def test_native_project_alias_can_be_used_for_filter_and_new_thread(self):
        self.a.projects=[{'id':'pa','name':'Shared','roots':[{'path':r'C:\same'}]}]
        self.b.projects=[{'id':'pb','name':'Shared','roots':[{'path':r'C:\same'}]}]
        original_call=self.b.call
        async def call(method,params):
            if method=='thread/start':
                self.assertEqual(params['projectId'],'pb')
                return {'thread':{**thread('new',8),'projectId':'pb'}}
            return await original_call(method,params)
        self.b.call=call
        page=await self.hub.request('client-b','thread/list',{'projectId':'pb'})
        self.assertTrue(page['data'])
        created=await self.hub.request('client-b','thread/start',{'projectId':'pb'})
        self.assertEqual(created['thread']['projectId'],'pa')

    async def test_started_notifications_use_same_project_ids_as_catalog(self):
        self.hub.project_aliases['B']['pb']='pa'
        await self.hub.notify('B',{'method':'thread/started','params':{'thread':{**thread('new',8),'projectId':'pb'}}})
        self.assertEqual(self.events_a[-1]['params']['thread']['projectId'],'pa')

    async def test_worker_reconnect_removes_only_disconnect_error_overrides(self):
        await self.hub.request('client-a','thread/list',{})
        await self.hub.backend_disconnected('A')
        await self.hub.backend_reconnected('A')
        page=await self.hub.request('client-a','thread/list',{})
        self.assertNotEqual(next(r for r in page['data'] if r['id']=='a')['status']['type'],'systemError')

    async def test_new_task_in_other_accounts_project_stays_on_creating_account(self):
        self.a.projects=[{'id':'pa','position':0,'name':'Shared','roots':[{'path':r'C:\project'}]}]
        self.b.projects=[]
        async def b_call(method,params):
            self.b.calls.append((method,copy.deepcopy(params)))
            if method=='project/list':return {'data':[], 'nextCursor':None}
            if method=='project/create':
                self.assertEqual(params['roots'],[{'path':r'C:\project'}])
                return {'project':{'id':'pb-local', 'position':0,'name':'Shared','roots':params['roots']}}
            if method=='thread/start':
                self.assertEqual(params['projectId'],'pb-local')
                return {'thread':{**thread('b-new',4),'projectId':'pb-local'}}
            raise AssertionError(method)
        self.b.call=b_call
        await self.hub.request('client-b','project/list',{})
        result=await self.hub.request('client-b','thread/start',{'projectId':'pa'})
        self.assertEqual(result['thread']['projectId'],'pa')
        self.assertEqual(self.hub.thread_owners['b-new'],'B')

    async def test_startup_reimport_reuses_exact_shared_project(self):
        project={'id':'pa','position':0,'name':'Shared','roots':[{'path':r'C:\project'}]}
        self.a.projects=[project]
        params={'idempotencyKey':'pa','name':'Shared','roots':project['roots']}
        for _ in range(2):
            result=await self.hub.request('client-b','project/import',params)
            self.assertEqual(result,{'project':project})
        self.assertNotIn('project/import',[method for method,_ in self.b.calls])


if __name__ == '__main__':
    unittest.main()

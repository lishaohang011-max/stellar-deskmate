import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from deskmate.config import Settings
from deskmate.project_history import History, LiveStatus, saved_statuses


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        profiles = {}
        for n in 'AB':
            home = self.base/n
            home.mkdir()
            profiles[n] = {'home':str(home)}
            db = sqlite3.connect(home/'state_5.sqlite')
            db.execute('create table project_roots(project_id, position, path)')
            db.executemany('insert into project_roots values (?,?,?)',
                           [(n+'1',0,'C:/Root'), (n+'2',0,'C:/root'), (n+'2',1,'C:/Other')])
            db.commit()
            db.close()
        self.h = History(Settings('dummy',self.base,profiles),'B',self.base/'config')
        self.row = dict(id='original',cwd='C:/ROOT',name='chat',createdAt=3,projectId='A1')
        self.h._catalog_call = AsyncMock(return_value={'data':[self.row]})

    async def test_live_status_uses_viewer_id_and_tracks_completion(self):
        alias = self.h.view(self.row, 'B1')['id']
        events = []
        live = LiveStatus(self.h, events.append)
        live.observer.start = AsyncMock(return_value=True)
        live.observer.observe = AsyncMock()
        await live.watch([alias, 'local-chat'])
        live.observer.observe.assert_awaited_once_with(['original'])

        await live.external_status('original', {'type': 'active', 'activeFlags': []})
        row = {'id': alias, 'status': {'type': 'notLoaded'}}
        live.overlay([row])
        self.assertEqual(row['status']['type'], 'active')
        await live.external_status('original', {'type': 'idle'})
        await live.external_status('original', {'type': 'idle'})
        self.assertEqual([event['params']['threadId'] for event in events], [alias, alias])
        self.assertEqual(events[-1]['params']['status']['type'], 'idle')
        await live.close()

    async def test_saved_turn_transitions_and_stale_turn(self):
        source = self.base / 'A'
        db = sqlite3.connect(source / 'thread_history_1.sqlite')
        self.addCleanup(db.close)
        now = int(time.time())
        with db:
            db.execute('create table thread_turns(thread_id, rollout_ordinal, status, started_at, completed_at)')
            db.executemany('insert into thread_turns values (?,?,?,?,?)', [
                ('active', 1, 'inProgress', now, None),
                ('stale', 1, 'inProgress', now - 600, None),
            ])
        self.assertEqual(saved_statuses(source, ['active'])['active']['type'], 'active')
        self.assertEqual(saved_statuses(source, ['stale'])['stale']['type'], 'notLoaded')
        with db:
            db.execute("update thread_turns set status='completed', completed_at=? where thread_id='active'", (now,))
        self.assertEqual(saved_statuses(source, ['active'])['active']['type'], 'idle')

    async def test_source_chat_appears_once_and_uses_separate_id(self):
        result={'data':[]}
        await self.h.merge('thread/list',{},result)
        refs=result['data']
        self.assertEqual({r['projectId'] for r in refs},{'B1'})
        self.assertEqual(len({r['id'] for r in refs}),1)
        for r in refs:
            self.assertNotEqual(r['id'],'original')
            self.assertEqual(r['name'], 'chat')
            self.assertFalse(r['canAcceptDirectInput'])
            with self.assertRaises(ValueError):
                await self.h.read('turn/start',{'threadId':r['id']})
        self.assertEqual(self.h._catalog_call.await_count,1)
        self.h._catalog_call.return_value={'thread':self.row}
        for r in refs:
            viewed=await self.h.read('thread/read',{'threadId':r['id']})
            self.assertEqual(viewed['thread']['id'],r['id'])
            self.assertEqual(viewed['thread']['name'], 'chat')
            self.assertEqual(viewed['thread']['projectId'],r['projectId'])

    async def test_explicit_id_beats_cwd(self):
        self.row['projectId']='A2'
        result={'data':[]}
        await self.h.merge('thread/list',{'projectId':'B1'},result)
        self.assertEqual(result['data'],[])
        await self.h.merge('thread/list',{'projectId':'B2'},result)
        self.assertEqual(len(result['data']),1)

    async def test_outside_roots_and_removed_profile(self):
        self.row.pop('projectId')
        self.row['cwd']='C:/Root'
        result={'data':[]}
        await self.h.merge('thread/list',{},result)
        self.assertFalse(result['data'])
        (self.base/'manager-removed.json').write_text(json.dumps(['A']))
        self.assertFalse(self.h.enabled())

    async def test_paginate_foreign_and_preserve_local(self):
        self.h._catalog_call.side_effect=[{'data':[], 'nextCursor':'two'}, {'data':[self.row]}]
        local={'id':'own','cwd':'C:/new'}
        result={'data':[local], 'nextCursor':'native'}
        await self.h.merge('thread/list',{},result)
        self.assertIn(local,result['data'])
        self.assertEqual(result['nextCursor'],'native')
        self.assertEqual(len(result['data']),2)
        for q in [{'cursor':'native'}, {'archived':True}]:
            tail={'data':[]}
            await self.h.merge('thread/list',q,tail)
            self.assertEqual(tail['data'],[])


    async def test_reopen_keeps_project_history_after_identity_change(self):
        before = {'data': []}
        await self.h.merge('thread/list', {}, before)
        # Authentication metadata can change independently of the project catalog.
        (self.base / 'B' / 'auth.json').write_text('{"fixture":"new identity"}')
        reopened = History(self.h.settings, 'B', self.h.config)
        reopened._catalog_call = AsyncMock(return_value={'data': [self.row]})
        after = {'data': []}
        await reopened.merge('thread/list', {}, after)
        self.assertTrue(before['data'])
        self.assertEqual(before, after)


    async def test_explicit_sidebar_assignment_wins_and_duplicate_pages_are_ignored(self):
        db = sqlite3.connect(self.base/'A'/'.codex-global-state.sqlite')
        with db:
            db.execute('create table settings(scope,key,value)')
            db.execute('insert into settings values (?,?,?)', (
                'global','thread-project-assignments',
                json.dumps({'original': {'projectKind':'local','projectId':'A2'}})))
        db.close()
        self.h._catalog_call.side_effect = [
            {'data':[self.row], 'nextCursor':'two'},
            {'data':[self.row]},
        ]
        result = {'data': [self.row]}
        await self.h.merge('thread/list', {}, result)
        self.assertEqual(len(result['data']), 1)
        self.assertEqual(result['data'][0]['projectId'], 'B2')
        self.assertNotEqual(result['data'][0]['id'], 'original')

    async def test_cold_restore_before_listing(self):
        alias = self.h.view(self.row, 'B1')['id']
        self.h.ids.clear()
        self.assertFalse(await self.h.resolve_alias('01a2886f-fec8-7c32-aee1-b64aafbbf6f4'))
        self.h._catalog_call.assert_not_awaited()
        self.assertTrue(await self.h.resolve_alias(alias))
        self.assertEqual(self.h.ids[alias], ('original','B1'))

    async def test_reverse_and_resume_anchors(self):
        h = History(self.h.settings, 'A', self.h.config)
        self.assertEqual(h.source, 'B')
        self.assertFalse(History(self.h.settings, 'C', self.h.config).enabled())
        row = dict(self.row,projectId='B1',historyMode='paginated')
        h._catalog_call = AsyncMock(side_effect=[
            {'data':[row]}, {'thread':row}, {'data':[], 'nextCursor':'older'},
            {'backwardsCursor':'turn','itemsRevision':'r'}, {'backwardsCursor':'item'}])
        rows = await h.snapshot()
        alias = next(iter(rows))
        self.assertEqual(rows[alias]['projectId'],'A1')
        result = await h.read('thread/resume',dict(threadId=alias,initialTurnsPage={'limit':4}))
        self.assertEqual(result['itemsBackwardsCursor'],'item')
        self.assertEqual(result['turnsBackwardsCursor'],'turn')
        self.assertEqual(result['itemsRevision'],'r')
        self.assertFalse(result['thread']['canAcceptDirectInput'])
        self.assertEqual(result['initialTurnsPage']['nextCursor'],'older')
        for call in h._catalog_call.await_args_list[-2:]:
            self.assertEqual(call.args[2]['sortDirection'],'desc')
            self.assertEqual(call.args[2]['threadId'],'original')

    async def test_live_delta_and_revoked_page(self):
        from deskmate.project_history import publish_changes
        rows = await self.h.snapshot()
        alias = next(iter(rows))
        events = []
        publish_changes({}, rows, events.append)
        publish_changes(rows, rows, events.append)
        publish_changes(rows, {alias:dict(rows[alias],name='new')}, events.append)
        publish_changes(rows, {}, events.append)
        self.assertEqual([e['method'] for e in events],
                         ['thread/started','thread/name/updated','thread/archived'])
        self.h._catalog_call.return_value={'thread':dict(self.row,projectId='A2')}
        with self.assertRaises(ValueError):
            await self.h.read('thread/items/list',{'threadId':alias})

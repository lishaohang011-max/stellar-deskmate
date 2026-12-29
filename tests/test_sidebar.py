import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch

from deskmate.sidebar import apply, exclusive, listing, plan, signature, sync


def project(name, *roots, ident=None):
    return dict(id=ident or name, name=name, roots=[dict(path='C:\\'+root) for root in roots])


class Sidebar(unittest.IsolatedAsyncioTestCase):
    def test_union_order_and_no_duplicates(self):
        a,b,c = [project(i,i) for i in '甲乙丙']
        slots=plan({'A':[a,b], 'B':[b,c]})
        self.assertEqual(signature(slots),signature([a,b,c]))
        self.assertEqual(slots[1]['ids'], {'A':'乙','B':'乙'})

    def test_same_name_different_directories(self):
        a=project('网站','网站')
        b=project('网站','网站 2','网站')
        self.assertEqual(len(plan({'A':[a],'B':[b]})),2)

    def test_unambiguous_extra_root(self):
        a=project('漫剧','1','2')
        b=project('漫剧','1','2','3')
        self.assertEqual(signature(plan({'A':[a],'B':[b]})),signature([b]))

    def test_overlapping_projects_preserved(self):
        a=project('同名','1',ident='first')
        b=project('同名','1','2',ident='second')
        self.assertEqual(len(plan({'A':[a,b],'B':[b,a]})),2)

    def test_case_and_trailing_slash(self):
        self.assertEqual(len(plan({'A':[project('a','Folder')],'B':[project('b','folder\\')]})),1)

    def test_empty_and_large(self):
        for count in [0,1,4,10,100,205]:
            rows=[project(str(i),str(i)) for i in range(count)]
            self.assertEqual(signature(plan({'A':rows,'B':list(reversed(rows))})),signature(rows))

    def test_fail_on_relative_path(self):
        with self.assertRaises(ValueError):
            plan({'A':[dict(id='x',name='test',roots=[dict(path='../bad')])]})

    async def test_cursor(self):
        worker=AsyncMock()
        worker.call.side_effect=[dict(data=[project('a','a')],nextCursor='next'),dict(data=[project('b','b')])]
        self.assertEqual(len(await listing(worker)),2)

    async def test_cursor_loop(self):
        worker=AsyncMock()
        worker.call.return_value=dict(data=[],nextCursor='repeat')
        with self.assertRaises(ValueError):
            await listing(worker)

    async def test_concurrent_change_is_not_overwritten(self):
        worker=AsyncMock()
        worker.call.return_value=dict(data=[project('new','new')])
        with self.assertRaises(ValueError):
            await apply(worker,'B',[],[])
        self.assertEqual(worker.call.await_count,1)

    async def test_skip_removed_and_prefer_a(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            settings=SimpleNamespace(source_path=path/'config.json',state_dir=path,
                                     profiles={n:dict(home=str(path)) for n in 'CBA'})
            (path/'manager-removed.json').write_text('["B"]',encoding='utf-8-sig')
            with exclusive(path),patch('deskmate.sidebar.read_all',return_value={'A':[],'C':[]}) as read:
                result=await sync(settings,True)
                read.assert_awaited_once_with(settings,['A','C'])
                self.assertFalse(result['changed'])
            with exclusive(path):
                self.assertFalse((path/'metadata-backups').exists())

import asyncio
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock,patch

from deskmate import live_layout as m
from deskmate.config import Settings
from deskmate.project_history import History


class LayoutTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.homes={n:base/n for n in "AB"}
        self.settings=Settings("stub",base,{n:dict(home=str(d)) for n,d in self.homes.items()},
                               source_path=base/"config.json")
        for name,d in self.homes.items():
            d.mkdir()
            with closing(sqlite3.connect(d/m.STATE)) as db,db:
                db.executescript("""
                CREATE TABLE projects(id,name,position);
                CREATE TABLE project_roots(project_id,path,position);
                CREATE TABLE threads(id,project_id,updated_at_ms,archived,title);
                """)
                for pos in (1,2):
                    proj=name+str(pos)
                    db.execute("insert into projects values(?,?,?)",(proj,"same",pos))
                    db.execute("insert into project_roots values(?,?,?)",(proj,"C:/root"+str(pos),0))
                for i in range(2):
                    db.execute("insert into threads values(?,?,1,0,'title')",(name+str(i)+'chat',name+'1'))
            with closing(sqlite3.connect(d/m.DESK)) as db,db:
                db.execute("create table settings(scope,key,value,unique(scope,key))")
                props={name+str(i):dict(name="same",rootPaths=["C:/root"+str(i)]) for i in (1,2)}
                state=dict(zip(m.desktop.KEYS,[props,list(props),{'local:'+str(d):{k:k for k in props}}]))
                state[m.ORDER]={'A1':dict(threadIds=['A1chat','A0chat'])} if name=='A' else {}
                for k,v in state.items():
                    db.execute("insert into settings values('global',?,?)",(k,json.dumps(v)))

    def test_mirror_and_reverse_order(self):
        self.assertEqual(m.mirror_orders(self.settings,'A'),1)
        self.assertEqual(m.mirror_orders(self.settings,'A'),0)
        d=self.homes['B']
        data=m.info(d)[2]
        self.assertEqual(list(data),['B1'])
        self.assertEqual(data['B1']['threadIds'][0],m.alias('B','A','B1','A1chat'))
        data['B1']['threadIds'].reverse()
        with closing(sqlite3.connect(d/m.DESK)) as db,db:
            db.execute("update settings set value=? where key=?",(json.dumps(data),m.ORDER))
        self.assertEqual(m.mirror_orders(self.settings,'B'),1)
        self.assertEqual(m.info(self.homes['A'])[2]['A1']['threadIds'],['A0chat','A1chat'])

    async def test_update_on_commit_only(self):
        changes=m.Changes(self.homes)
        self.addCleanup(changes.close)
        changes.changed()
        self.assertFalse(changes.changed())
        with closing(sqlite3.connect(self.homes['B']/m.STATE)) as db:
            db.execute("update threads set title='new'")
            self.assertFalse(changes.changed())
            db.commit()
            await asyncio.wait_for(changes.wait(),3)
            self.assertEqual(changes.changed(),{('B',m.STATE)})
            self.assertFalse(changes.changed())

    def test_desktop_drag_b_leads(self):
        before={k:m.layout(v) for k,v in self.homes.items()}
        with closing(sqlite3.connect(self.homes['B']/m.DESK)) as db,db:
            db.execute("update settings set value=? where key='project-order'",(json.dumps(['B2','B1']),))
        with patch('deskmate.sidebar.sync',new_callable=AsyncMock) as sync:
            m.reconcile(self.settings,before)
            self.assertEqual(sync.await_args.args[1:],(True,'B',True))

    def test_simultaneous_changes_no_overwrite(self):
        before={k:m.layout(v) for k,v in self.homes.items()}
        for home in self.homes.values():
            with closing(sqlite3.connect(home/m.STATE)) as db,db:
                db.execute("update projects set position=3-position")
        with patch('deskmate.sidebar.sync',new_callable=AsyncMock) as sync:
            m.reconcile(self.settings,before)
            sync.assert_not_called()

    async def test_idle_does_not_request_history_again(self):
        history=History(self.settings,'B',self.settings.source_path)
        history._catalog_call=AsyncMock(return_value={'data':[]})
        live=AsyncMock()
        live.dirty=asyncio.Event()
        live.emit=lambda msg:None
        count=0
        async def ticks():
            nonlocal count
            count+=1
            if count==3:
                with closing(sqlite3.connect(self.homes['A']/m.STATE)) as db,db:
                    db.execute("update threads set updated_at_ms=9")
            if count==6:
                raise asyncio.CancelledError()
        with patch.object(m.Changes,'wait',side_effect=ticks):
            with self.assertRaises(asyncio.CancelledError):
                await history.follow(live)
        self.assertEqual(history._catalog_call.await_count,2)


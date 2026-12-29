import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from deskmate import desktop_projects as dp
from deskmate.sidebar import signature


class DesktopProjects(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.path=self.home/'.codex-global-state.sqlite'
        self.before={'local-projects':{'old':dict(id='old',name='工作',rootPaths=['C:\\work'])},
                     'project-order':['old']}
        self.native=[dict(id='new',name='新增',roots=[dict(path='C:\\new')]),
                     dict(id='work',name='工作',roots=[dict(path='C:\\work'),dict(path='C:\\extra')])]
        db=sqlite3.connect(self.path)
        with db:
            db.execute('create table settings(scope text,key text,value text,primary key(scope,key)) without rowid')
            for k,v in self.before.items():
                db.execute('insert into settings values(?,?,?)',('global',k,json.dumps(v)))
            db.execute("insert into settings values('owner','project-order','original')")
            db.execute("insert into settings values('global','thread-project-assignments','original')")
        db.close()

    def test_desktop_keeps_ids_and_private_settings(self):
        after=dp.project_view(self.home,self.before,self.native)
        dp.save(self.home,self.before,after)
        saved=dp.load(self.home)
        self.assertEqual(saved['project-order'][1],'old')
        self.assertEqual(signature(dp.rows(saved)),signature(self.native))
        self.assertEqual(dp.project_view(self.home,saved,self.native),saved)
        db=sqlite3.connect(self.path)
        self.assertEqual(db.execute("select count(*) from settings where value='original'").fetchone()[0],2)
        db.close()

    def test_changed_during_sync(self):
        after=dp.project_view(self.home,self.before,self.native)
        with self.assertRaises(ValueError):
            dp.save(self.home,{},after)
        self.assertEqual(dp.load(self.home),self.before)

    def test_no_implicit_deletion(self):
        with self.assertRaises(ValueError):
            dp.project_view(self.home,self.before,self.native[:1])

    def test_unknown_desktop_not_created(self):
        self.assertIsNone(dp.load(self.home/'missing'))
        self.assertFalse((self.home/'missing').exists())

import os
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from deskmate.activity import directory, prepare, snapshot


class ActivityTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.config=self.base/'settings.json'
        self.config.write_text(json.dumps(dict(codex=sys.executable,stateDir=temp.name,
             profiles={name:dict(home=str(self.base/name)) for name in 'AB'})))
        for name in 'AB':
            root=self.base/name
            root.mkdir()
            db=sqlite3.connect(root/'state_5.sqlite')
            with db:
                db.execute('create table threads(id,title,cwd,rollout_path,updated_at,archived)')
                db.executemany('insert into threads values(?,?,?,?,?,?)',[
                    (str(i),'示例',temp.name,str(root/'task.jsonl'),i,int(i==160)) for i in range(161)])
            db.close()
        self.log=self.base/'A'/'task.jsonl'
        self.event('task_started')

    def event(self,kind):
        with self.log.open('a') as f:
            f.write(json.dumps(dict(type='event_msg',payload=dict(type=kind)))+'\n')

    def test_all_active_rows_and_hidden_accounts(self):
        self.assertEqual(len(directory(self.config)['items']),320)
        (self.base/'manager-removed.json').write_text('["B"]')
        self.assertEqual(len(directory(self.config)['items']),160)

    def test_rolling_preview(self):
        with self.log.open('a') as f:
            for role in ('developer','system','user','assistant','tool'):
                f.write(json.dumps(dict(type='response_item',payload=dict(
                    type='message',role=role,content=role)))+'\n')
        item=snapshot(self.config,'A','1')
        self.assertFalse(item['ready'])
        self.assertEqual(item['text'],'我 · user\n\n助手 · assistant')
        self.event('task_complete')
        self.assertTrue(snapshot(self.config,'A','1')['ready'])
        with self.log.open('a') as f:
            f.write('{"type":')
        self.assertFalse(snapshot(self.config,'A','1')['ready'])

    def test_denies_unknown_or_archived(self):
        with self.assertRaises(KeyError):
            snapshot(self.config,'missing','1')
        with self.assertRaises(ValueError):
            snapshot(self.config,'A','160')

    @patch('deskmate.activity.check_login',return_value={'status':'登录已验证','email':'B'})
    def test_source_changes_or_identity_switch_blocks_send(self, login):
        self.event('task_complete')
        view=snapshot(self.config,'A','1')
        req=dict(source='A',id='1',target='B',expected='B',cwd=view['cwd'],
                 prompt='next',context='prior',revision=view['revision'])
        with self.assertRaises(ValueError):
            prepare(self.config,{**req,'expected':'someone else'})
        with self.assertRaises(ValueError):
            prepare(self.config,{**req,'target':'A'})
        with self.assertRaises(ValueError):
            prepare(self.config,{**req,'cwd':str(self.base/'B')})
        self.event('task_started')
        with self.assertRaises(ValueError):
            prepare(self.config,req)

    @unittest.skipUnless(os.name=='nt','Windows extended path')
    def test_extended_path_stays_within_source(self):
        from deskmate.task_library import safe_path
        home=self.base/'A'
        prefix=chr(92)*2+'?'+chr(92)
        self.assertEqual(safe_path(home,Path(prefix+str(self.log))),self.log.resolve())
        with self.assertRaises(ValueError):
            safe_path(self.base/'B',Path(prefix+str(self.log)))

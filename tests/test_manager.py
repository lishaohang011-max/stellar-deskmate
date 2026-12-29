import json,sys,tempfile,unittest
from pathlib import Path
from deskmate.manager import Registry

class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.config=self.base/'config.local.json'
        self.config.write_text(json.dumps({'codex':sys.executable,'stateDir':str(self.base/'runtime'),
            'profiles':{name:{'home':str(self.base/name/'.codex'),'app':sys.executable,'electronData':str(self.base/'windows'/name)} for name in ('A','B')}}),encoding='utf-8')
        self.registry=Registry(self.config)
    def test_list_does_not_launch_or_copy_accounts(self):
        rows=self.registry.list_profiles()
        self.assertEqual([r['id'] for r in rows],['A','B'])
        self.assertFalse(any((self.base/n/'.codex').exists() for n in ('A','B')))
    def test_six_accounts_have_distinct_homes_without_auth_or_projects_copies(self):
        for n in range(4):self.registry.add('新账号 '+str(n))
        rows=self.registry.list_profiles()
        self.assertEqual(len(rows),6)
        self.assertEqual(len({r['home'] for r in rows}),6)
        self.assertEqual(len({r['electronData'] for r in rows}),6)
        self.assertFalse(list(self.base.rglob('auth.json')))
    def test_rename_keeps_auth_home_and_profile_id(self):
        before=self.registry.list_profiles()[1]
        self.registry.rename('B','工作账号')
        after=self.registry.list_profiles()[1]
        self.assertEqual(after['name'],'工作账号');self.assertEqual(after['home'],before['home'])
        self.assertEqual(after['id'],'B')
    def test_unknown_profile_and_empty_label_rejected(self):
        with self.assertRaises(ValueError):self.registry.rename('missing','Name')
        with self.assertRaises(ValueError):self.registry.add('  ')

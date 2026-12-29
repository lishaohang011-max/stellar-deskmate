import copy,unittest,json,tempfile
from pathlib import Path
from types import SimpleNamespace
from deskmate.project_metadata import merge_metadata,synchronize

class MetadataTests(unittest.TestCase):
    def test_duplicate_in_b_does_not_spread_to_a_and_preserves_b_server_mapping(self):
        key='app-server-project-id-by-legacy-project-id-by-host'
        row={'name':'One','rootPaths':[r'C:\project']}
        a={'local-projects':{'legacy':dict(row,id='legacy')},key:{'local:A':{'legacy':'pa'}}}
        b={'local-projects':{'legacy':dict(row,id='legacy'),'pa':dict(row,id='pa')},
           key:{'local:B':{'legacy':'pa','pa':'pb'}}}
        clean_a=merge_metadata([a,b],a,'local:A')
        clean_b=merge_metadata([a,b],b,'local:B')
        self.assertEqual(set(clean_a['local-projects']),{'legacy'})
        self.assertEqual(set(clean_b['local-projects']),{'legacy'})
        self.assertEqual(clean_b[key]['local:B'],{'legacy':'pb'})
        self.assertEqual(merge_metadata([clean_a,clean_b],clean_b,'local:B'),clean_b)

    def test_union_group_pointers_and_keep_target_account_state(self):
        source={'local-projects':{'p':{'id':'p','name':'One','rootPaths':[r'C:\project'],'createdAt':1,'updatedAt':2}},'project-order':['p'],
                'app-server-project-id-by-legacy-project-id-by-host':{'local:A':{'p':'server-p'}},'private-setting':'A'}
        target={'private-setting':'B','app-server-project-id-by-legacy-project-id-by-host':{'local:B':{}},'checkpoint':12}
        original=copy.deepcopy(source)
        result=merge_metadata([source,target],target,'local:B')
        self.assertEqual(result['local-projects'],source['local-projects'])
        self.assertEqual(result['project-order'],['p'])
        self.assertEqual(result['app-server-project-id-by-legacy-project-id-by-host']['local:B']['p'],'server-p')
        self.assertEqual(result['private-setting'],'B');self.assertEqual(result['checkpoint'],12)
        self.assertEqual(source,original)
    def test_conflicting_ids_never_silently_change_original_project(self):
        a={'local-projects':{'p':{'id':'p','rootPaths':[r'C:\a']}}}
        b={'local-projects':{'p':{'id':'p','rootPaths':[r'C:\b']}}}
        with self.assertRaises(ValueError):merge_metadata([a,b],b,'local:B')

    def test_new_account_gets_only_project_pointers_without_touching_live_account(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);a=root/'A';a.mkdir();c=root/'C'/'.codex'
            original=(json.dumps({'local-projects':{'p':{'id':'p','name':'Shared','rootPaths':[str(root/'existing-project')],'createdAt':1,'updatedAt':1}},'project-order':['p'],'account-pref':'keep'})+'\n').encode('utf-8')
            (a/'.codex-global-state.json').write_bytes(original)
            settings=SimpleNamespace(profiles={'A':{'home':str(a)},'C':{'home':str(c)}},state_dir=root/'runtime')
            report=synchronize(settings,only_profiles={'C'})
            self.assertEqual(report['updatedProfiles'],['C'])
            self.assertEqual((a/'.codex-global-state.json').read_bytes(),original)
            self.assertEqual(json.loads((c/'.codex-global-state.json').read_text(encoding='utf-8'))['local-projects']['p']['name'],'Shared')
            self.assertFalse((c/'auth.json').exists())
            self.assertFalse((root/'existing-project').exists())

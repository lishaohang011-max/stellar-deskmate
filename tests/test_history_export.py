import json,tempfile,unittest,os
from pathlib import Path
from deskmate.history_export import HistoryExporter

class HistoryExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)/'home';self.home.mkdir()
        self.source=self.home/'source.jsonl';self.export=HistoryExporter([self.home],Path(self.tmp.name)/'private')
    def write(self,meta=None):
        rows=[{'type':'session_meta','payload':{'id':'source','history_mode':'paginated',**(meta or {})}},
              {'type':'world_state','payload':{'full':True,'state':{}}},
              {'type':'token_usage_record','payload':{'thread_id':'source','usage':{}}},
              {'type':'inter_agent_communication_metadata','payload':{'thread_id':'source','message_id':'reference'}},
              {'type':'response_item','payload':{'type':'message','role':'user','content':[{'type':'input_text','text':'context'}]}},
              {'type':'response_item','payload':{'type':'function_call_output','call_id':'x','output':'tool-result'}}]
        self.source.write_text('\n'.join(json.dumps(r) for r in rows)+'\n',encoding='utf-8')
        return self.source.read_bytes(),rows
    def test_export_retains_context_and_tools_without_changing_original(self):
        before,rows=self.write();out=self.export.snapshot({'id':'source','path':str(self.source)})
        actual=[json.loads(x) for x in Path(out).read_text(encoding='utf-8').splitlines()]
        self.assertEqual(actual[1:],rows[1:]);self.assertEqual(actual[0]['payload']['history_mode'],'legacy')
        self.assertEqual(self.source.read_bytes(),before)
    def test_inherited_or_compressed_history_is_rejected_not_silently_truncated(self):
        self.write({'history_base':{'thread_id':'parent','end_ordinal_exclusive':3}})
        with self.assertRaisesRegex(ValueError,'inherited'):self.export.snapshot({'id':'source','path':str(self.source)})
    def test_outside_profile_and_wrong_id_rejected(self):
        self.write()
        with self.assertRaises(ValueError):self.export.snapshot({'id':'other','path':str(self.source)})
        with self.assertRaises(ValueError):HistoryExporter([],self.home).snapshot({'id':'source','path':str(self.source)})
    @unittest.skipUnless(os.name=='nt','Windows extended path semantics')
    def test_native_extended_path_prefix_stays_inside_same_home(self):
        self.write()
        out=self.export.snapshot({'id':'source','path':'\\\\?\\'+str(self.source.resolve())})
        self.assertTrue(Path(out).is_file())

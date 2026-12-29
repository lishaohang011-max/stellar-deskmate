import unittest
import tempfile
import sqlite3
import json
from pathlib import Path
from contextlib import closing
from deskmate import pair_view as pv
from deskmate.activity import indexed_tail
from deskmate.project_history import saved_statuses

class PairTests(unittest.TestCase):
    def test_partial_order_follows_visible_projects(self):
        src={pv.ORDER:[pv.PREFIX+'3'],pv.SECTIONS:{'b':{'sections':[
            dict(name=pv.GROUP,id='g',itemKeys=[pv.PREFIX+'2'])]}}}
        result=pv.translate(src,{},dict(zip('1234','abcd')))
        self.assertEqual(result[pv.ORDER],[pv.PREFIX+i for i in 'cabd'])

    def test_reset_left_layout(self):
        src={pv.ORDER:[pv.PREFIX+'2',pv.PREFIX+'1'],pv.EXPAND+'2':False}
        dst={pv.ORDER:[pv.PREFIX+'old','cloud:x',pv.PREFIX+'a',pv.PREFIX+'b'],
             pv.EXPAND+'old':True,pv.EXPAND+'a':True,pv.LIST:False}
        ids={'1':'a','2':'b'}
        aligned=pv.translate(src,dst,ids)
        self.assertEqual(aligned,{pv.ORDER:[pv.PREFIX+'b','cloud:x',pv.PREFIX+'a'],
                                  pv.EXPAND+'b':False})
        self.assertEqual(pv.translate(src,aligned,ids),aligned)

    def test_section_order_and_private_roots(self):
        a={pv.SECTIONS:{"a":{"sections":[dict(name=pv.GROUP,id="s",itemKeys=[pv.PREFIX+"a",pv.PREFIX+"private"])],"sectionOrder":["pinned","custom:s","threads"]}}}
        b={pv.SECTIONS:{"b":{"sections":[],"sectionOrder":["custom:other"]}}}
        result=pv.translate(a,b,{"a":"b"},"native")
        group=pv.group(result)
        self.assertEqual(group["itemKeys"],[pv.PREFIX+"b"])
        self.assertEqual(pv.custom(result)["sectionOrder"],["pinned","custom:"+group["id"],"threads","custom:other"])
        self.assertEqual(pv.translate(a,result,{"a":"b"}),result)
        self.assertFalse(pv.group(b))

    def test_late_join_and_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp).resolve()
            log=d/"file.jsonl"
            log.write_bytes(b"{}\n")
            with closing(sqlite3.connect(d/"thread_history_1.sqlite")) as con,con:
                con.executescript("""
                CREATE TABLE thread_turns(thread_id,rollout_ordinal,status,started_at,completed_at,rollout_end_byte_offset);
                INSERT INTO thread_turns VALUES('t',1,'inProgress',1,NULL,NULL);
                CREATE TABLE thread_items(thread_id,rollout_ordinal,item_type,item_json);
                """)
                for pos,(tp,body) in enumerate([("userMessage",dict(content=[dict(type="text",text="hello")])),("agentMessage",dict(text="ok")),("commandExecution",dict(text="private"))]):
                    con.execute("insert into thread_items values(?,?,?,?)",("t",pos,tp,json.dumps(body)))
            with closing(sqlite3.connect(d/"state_5.sqlite")) as con,con:
                con.execute("create table threads(id,rollout_path,archived)")
                path=str(log)
                if __import__("os").name=="nt":
                    path=chr(92)*2+"?"+chr(92)+path
                con.execute("insert into threads values(?,?,0)",("t",path))
            self.assertEqual(saved_statuses(d,["t"])["t"]["type"],"active")
            snap=indexed_tail(d,"t",log)
            self.assertEqual(snap["status"],"运行中")
            self.assertIn("hello",snap["text"])
            self.assertIn("ok",snap["text"])
            self.assertNotIn("private",snap["text"])

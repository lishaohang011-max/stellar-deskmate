"""Windows launch integration test using a local fake CLI and disposable profiles."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
STUB = r"""
using System;
using System.IO;
using System.Web.Script.Serialization;
class Tester {
 static string Env(string k){return Environment.GetEnvironmentVariable(k);}
 static void Main(string[] args) {
  string home=Env("CODEX_HOME");
  if(args.Length>0 && args[0]=="app-server"){
   var json=new JavaScriptSerializer();
   string line;
   while((line=Console.ReadLine())!=null) {
    dynamic m=json.DeserializeObject(line);
    if(!m.ContainsKey("id"))continue;
    string who=File.ReadAllText(Path.Combine(home,"identity"));
    object result=new {};
    if(m["method"]=="project/list"){File.WriteAllText(Path.Combine(home,"listed"),"yes");result=new {data=new object[0]};}
    if(m["method"]=="account/read")result=new {account=new {type="chatgpt",email=who}};
    if(m["method"]=="account/rateLimits/read")result=new {accountId=who};
    Console.WriteLine(json.Serialize(new {id=m["id"],result=result}));
   }
   return;
  }
  if(args.Length>0 && args[0]=="exec"){
   string body=Console.In.ReadToEnd();
   File.WriteAllText(Path.Combine(home,"called"),Environment.CurrentDirectory+"|"+String.Join(" ",args)+"|"+body);
   if(body.Contains("wait-for-stop"))System.Threading.Thread.Sleep(30000);
   var events=new JavaScriptSerializer();
   Console.WriteLine(events.Serialize(new {type="item.completed",item=new {type="agent_message",text="ok"}}));
   Console.WriteLine(events.Serialize(new {type="turn.completed"}));
   return;
  }
  if(Env("DESKMATE_HISTORY")=="projects" && File.Exists(Env("CODEX_CLI_PATH"))){
   File.WriteAllText(Path.Combine(home,"history"),Env("DESKMATE_PROFILE"));
  }
  if(Env("WORKBUDDY_INSTANCE_NUMBER")!=null){
   File.WriteAllText(Path.Combine(Env("USERPROFILE"),"seen"),Env("WORKBUDDY_INSTANCE_NUMBER")+"|"+Env("WORKBUDDY_USER_DATA_DIR"));return;
  }
  File.WriteAllText(Path.Combine(home,"seen"),Env("CODEX_ELECTRON_USER_DATA_PATH")+"|"+args[0]+"|"+(Env("CODEX_CLI_PATH")==null&&Env("OPENAI_API_KEY")==null&&Env("DESKMATE_PROFILE")==null));
 }
}
"""

@unittest.skipUnless(os.name=='nt','Windows-only launcher')
class LaunchIntegration(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name) / '两个 profiles'
        self.base.mkdir()
        self.exe = self.base/'fake.exe'
        source = self.base/'Stub.cs'
        source.write_text(STUB, encoding='utf-8')
        compiler = Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        subprocess.run([str(compiler), '/nologo','/target:exe','/r:System.Web.Extensions.dll',
                        '/r:Microsoft.CSharp.dll','/out:'+str(self.exe),str(source)],check=True)
        self.config = self.base/'config.json'
        profiles = {}
        for name in 'AB':
            folder = self.base/name
            folder.mkdir()
            (folder/'identity').write_text(name)
            profiles[name] = dict(home=str(folder), app=str(self.exe),electronData=str(self.base/('window'+name)))
        self.config.write_text(json.dumps(dict(codex=str(self.exe),stateDir=str(self.base/'runtime'),
                                            profiles=profiles),ensure_ascii=False),encoding='utf-8')

    def launch(self, script, *params):
        env=dict(os.environ, OPENAI_API_KEY='test-only', CODEX_CLI_PATH='stub', DESKMATE_PROFILE='test')
        env.pop('PSModulePath',None)
        env.pop('WORKBUDDY_INSTANCE_NUMBER',None)
        return subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
                              '-File',str(ROOT/'scripts'/script),*params],capture_output=True,
                              env=env, timeout=30)

    def read_seen(self, name):
        path=self.base/name/'seen'
        for _ in range(40):
            if path.exists() and path.stat().st_size:return path.read_text()
            time.sleep(.05)
        self.fail('No launch record for '+name)

    def test_guard_and_separate_windows(self):
        params=['Start-Deskmate.ps1','-Config',str(self.config),'-Python',sys.executable,'-Profiles','A,B']
        ident=self.base/'B'/'identity'
        ident.write_text('A')
        self.assertNotEqual(self.launch(*params).returncode,0)
        self.assertFalse(list(self.base.glob('*/seen')))
        ident.write_text('B')
        result=self.launch(*params)
        self.assertEqual(result.returncode,0,result.stderr)
        for name in 'AB':
            self.assertTrue((self.base/name/'listed').exists())
            data=str(self.base/('window'+name))
            self.assertEqual(self.read_seen(name),data+'|--user-data-dir='+data+'|True')
        self.assertFalse((self.base/'runtime/runtime.json').exists())

    def test_receiving_only_launch(self):
        for flag in ('independent.flag','receive-B-in-A.flag'):
            (self.config.parent/flag).touch()
        result=self.launch('Start-Deskmate.ps1','-Config',str(self.config),'-Python',sys.executable,
                           '-Profiles','A,B','-ProjectHistory')
        self.assertEqual(result.returncode,0,result.stderr)
        for name in 'AB':
            self.read_seen(name)
            self.assertFalse((self.base/name/'listed').exists())
        self.assertTrue((self.base/'A'/'history').exists())
        self.assertFalse((self.base/'B'/'history').exists())

    def test_independent_launch_skips_catalog_and_adapter(self):
        (self.config.parent/'independent.flag').touch()
        result=self.launch('Start-Deskmate.ps1','-Config',str(self.config),'-Python',sys.executable,
                           '-Profiles','B','-ProjectHistory','-LoginOnly')
        self.assertEqual(result.returncode,0,result.stderr)
        self.read_seen('B')
        for name in 'AB':
            for item in ('listed','history'):
                self.assertFalse((self.base/name/item).exists())

    def test_manager_single_launch_loads_history(self):
        result=self.launch('Start-Deskmate.ps1','-Config',str(self.config),'-Python',sys.executable,
                           '-Profiles','B','-ProjectHistory','-LoginOnly')
        self.assertEqual(result.returncode,0,result.stderr)
        self.read_seen('B')
        self.assertEqual((self.base/'B'/'history').read_text(),'B')
        self.assertFalse((self.base/'A'/'seen').exists())

    def test_login_only_also_syncs_before_launch(self):
        result=self.launch('Start-Deskmate.ps1','-Config',str(self.config),'-Python',sys.executable,
                           '-Profiles','B','-LoginOnly')
        self.assertEqual(result.returncode,0,result.stderr)
        for name in 'AB':
            self.assertTrue((self.base/name/'listed').exists())
        self.assertFalse((self.base/'A'/'seen').exists())
        self.read_seen('B')

    def test_workbuddy_uses_secondary_directory(self):
        for sub in ['AppData/Local','AppData/Roaming','.workbuddy']:
            (self.base/'B'/sub).mkdir(parents=True)
        result=self.launch('Start-WorkBuddy.ps1','-Instance','2','-Executable',str(self.exe),
                           '-IsolatedProfile',str(self.base/'B'))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.read_seen('B'),'2|'+str(self.base/'B/.workbuddy/app'))

    def test_quit_refuses_unmanaged_process(self):
        own = os.getpid()
        result = self.launch('Exit-CodexWindow.ps1','-Config',str(self.config),'-ProfileId','B',
                             '-ProcessId',str(own),'-Started','1','-WindowHandle','1')
        self.assertNotEqual(result.returncode,0)
        self.assertIn(b'Instance mismatch', result.stderr)

    def test_quit_labels_exclude_logout_and_close(self):
        import re
        script=(ROOT/'scripts'/'Exit-CodexWindow.ps1').read_text(encoding='utf-8-sig')
        pattern=script.split("Name.Trim() -match '")[1].split("'")[0]
        for name in ('退出 ChatGPT Ctrl+Q','Quit Codex','退出 ChatGPT'):
            self.assertRegex(name,pattern)
        for name in ('退出登录','关闭 Ctrl+W','退出 ChatGPT 账号','Quit and log out'):
            self.assertNotRegex(name,pattern)

    def test_activity_uses_selected_cli_and_original_directory(self):
        import sqlite3
        from deskmate.activity import snapshot
        cwd=self.base/'project'
        cwd.mkdir()
        log=self.base/'A'/'selected.jsonl'
        log.write_text(json.dumps(dict(type='event_msg',payload=dict(type='task_complete')))+'\n')
        db=sqlite3.connect(self.base/'A'/'state_5.sqlite')
        with db:
            db.execute('create table threads(id,cwd,rollout_path,archived)')
            db.execute('insert into threads values(?,?,?,0)',('1',str(cwd),str(log)))
        db.close()
        view=snapshot(self.config,'A','1')
        request=dict(source='A',id='1',target='B',expected='B',cwd=str(cwd),
                     prompt='next',context='prior',revision=view['revision'])
        result=subprocess.run([sys.executable,'-X','utf8','-m','deskmate.activity',
                               '--config',str(self.config),'run'],cwd=ROOT,
                              input=json.dumps(request)+'\n',capture_output=True,
                              encoding='utf-8',timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertTrue(json.loads(result.stdout.splitlines()[-1])['done'])
        self.assertFalse((self.base/'A'/'called').exists())
        called=(self.base/'B'/'called').read_text()
        self.assertTrue(called.startswith(str(cwd)+'|exec --json --sandbox read-only'))
        self.assertIn('prior',called)
        self.assertIn('next',called)

        request['prompt']='wait-for-stop'
        child=subprocess.Popen([sys.executable,'-X','utf8','-m','deskmate.activity',
                                '--config',str(self.config),'run'],cwd=ROOT,
                               stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                               encoding='utf-8')
        with child:
            child.stdin.write(json.dumps(request)+chr(10))
            child.stdin.flush()
            self.assertIn('核对',child.stdout.readline())
            self.assertIn('提交',child.stdout.readline())
            out,err=child.communicate('stop'+chr(10),timeout=10)
        self.assertNotEqual(child.returncode,0)
        self.assertIn('停止',out)

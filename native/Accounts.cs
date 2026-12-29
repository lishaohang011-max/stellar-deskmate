using System;
using System.IO;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace CodexDeskmate {
 public sealed partial class ManagerForm {
  static readonly Dictionary<string,string> sites=new Dictionary<string,string>{
   {"Gemini","https://gemini.google.com/app"},{"Grok","https://grok.com/"},
   {"Claude Code","https://claude.com/claude-code"},{"Claude","https://claude.ai/"},{"ChatGPT","https://chatgpt.com/"},
   {"DeepSeek","https://chat.deepseek.com/"},{"豆包","https://www.doubao.com/"},
   {"腾讯元宝","https://yuanbao.tencent.com/"},{"Kimi","https://www.kimi.com/"},
   {"Copilot","https://copilot.microsoft.com/"},{"通义千问","https://www.qianwen.com/"}
  };
  public sealed class AccountBook {
   public Dictionary<string,string> alias=new Dictionary<string,string>();
   public Dictionary<string,string> web=new Dictionary<string,string>();
   public List<string> trash=new List<string>();
  }
  AccountBook accounts;
  string AccountPath {get{return Path.Combine(Path.GetDirectoryName(config),"manager-ai.json");}}
  readonly Dictionary<string,Form> windowsAI=new Dictionary<string,Form>();
  readonly HashSet<string> clearing=new HashSet<string>();
  readonly Dictionary<string,string> hints=new Dictionary<string,string>();
  void LoadAccounts(){
   if(accounts!=null)return;
   try{
    accounts=File.Exists(AccountPath)?wire.Deserialize<AccountBook>(File.ReadAllText(AccountPath)):new AccountBook();
    foreach(var kv in accounts.web){
     Guid id;
     if(!Guid.TryParseExact(kv.Key,"N",out id)||!sites.ContainsKey(kv.Value)||!accounts.alias.ContainsKey(kv.Key))throw new InvalidDataException();
    }
    if(accounts.alias==null||accounts.trash==null)throw new InvalidDataException();
   }catch(Exception){
    accounts=new AccountBook();accountReadFailed=true;
    Emit(new{type="error",text="网页账号列表无法读取，已禁止覆盖 manager-ai.json。"});
   }
  }
  bool accountReadFailed;
  void SaveAccounts(AccountBook next){
   if(accountReadFailed)throw new IOException("请先检查 manager-ai.json");
   string temp=AccountPath+"."+Guid.NewGuid().ToString("N")+".tmp";
   File.WriteAllText(temp,wire.Serialize(next));
   if(File.Exists(AccountPath))File.Replace(temp,AccountPath,null);else File.Move(temp,AccountPath);
   accounts=next;
  }
  const string ClaudeCode="Claude Code";
  readonly Dictionary<string,System.Diagnostics.Process> terminals=new Dictionary<string,System.Diagnostics.Process>();
  static string ClaudeExecutable(){
   string home=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
   var paths=new List<string>{Path.Combine(home,".local","bin")};
   paths.AddRange((Environment.GetEnvironmentVariable("PATH")??"").Split(';'));
   foreach(string entry in paths){
    string folder=entry.Trim().Trim('"');
    if(folder.Length<3||folder[1]!=':'||folder[2]!='\\')continue;
    try{
     var file=Path.Combine(folder,"claude.exe");
     if(File.Exists(file))return file;
    }catch(ArgumentException){}
   }
   return null;
  }
  void StartClaude(string id){
   System.Diagnostics.Process current;
   if(terminals.TryGetValue(id,out current)){
    if(current.MainWindowHandle!=IntPtr.Zero){Native.ShowWindow(current.MainWindowHandle,9);Native.SetForegroundWindow(current.MainWindowHandle);}
    else Emit(new{type="notice",text="Claude Code 已启动，请在终端查看。"});
    return;
   }
   string exe=ClaudeExecutable();
   if(exe==null)throw new Exception("已保存预设。请先安装 Claude Code（claude.exe），可从卡片菜单查看安装说明。");
   using(var dialog=new FolderBrowserDialog{Description="选择 Claude Code 的工作目录"}){
    if(dialog.ShowDialog(this)!=DialogResult.OK)return;
    var proc=System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(exe){WorkingDirectory=dialog.SelectedPath,UseShellExecute=true});
    if(proc==null)return;
    terminals[id]=proc;
    proc.Exited+=delegate{PostUI(delegate{terminals.Remove(id);proc.Dispose();PushState();});};
    proc.EnableRaisingEvents=true;
   }
  }
  void AppendWeb(List<object> rows){
   foreach(var kv in accounts.web){
    string id=kv.Key,label=accounts.alias[id],hint=null;
    bool cli=kv.Value==ClaudeCode,open=windowsAI.ContainsKey(id)||terminals.ContainsKey(id);
    rows.Add(new{id=id,name=label,label=label,provider=kv.Value,cli=cli,web=true,buddy=false,removed=accounts.trash.Contains(id),
     state=open?"已打开":"未打开",open=open,pid=0,plain=false,
     login=cli?"终端管理":clearing.Contains(id)?"正在退出":hints.TryGetValue(id,out hint)?"页面有账号提示":"未核验",email=hint});
   }
  }
  async Task<bool> AccountAction(Input m,Profile p){
   if(m.cmd=="discover"){
    string result=await Task.Run(()=>Run(WindowsPowerShell(),"-NoProfile -ExecutionPolicy Bypass -File "+Q(Path.Combine(root,"scripts","Discover-AI.ps1")),true));
    var detected=new List<string>(wire.Deserialize<string[]>(result));
    if(ClaudeExecutable()!=null)detected.Add(ClaudeCode);
    Emit(new{type="found",items=detected});return true;
   }
   if(m.cmd=="logout"&&p!=null&&!IsWorkBuddy(p.id)&&!removed.Contains(p.id)){
    if(checkingLogin)throw new Exception("正在核验登录，请稍后重试。");
    Work(delegate{Registry("logout","--profile "+Q(p.id));},delegate{
     loginStatus.Remove(p.id);RefreshLogin();Emit(new{type="notice",text="此 Codex 配置已退出登录，已打开的客户端可能需要重启。"});
    });return true;
   }
   if(m.cmd=="launch"||m.cmd=="close"){
    var ids=new HashSet<string>(m.ids??new string[0]);
    if(m.cmd=="launch"&&ids.Count>4)throw new Exception("为避免同时启动过多窗口，每批最多 4 个。");
    ids.RemoveWhere(id=>id==null||!accounts.web.ContainsKey(id)||accounts.trash.Contains(id));
    if(ids.Count==0)return false;
    if(m.cmd=="close"&&MessageBox.Show(this,"关闭所选网页窗口？未发送的内容可能丢失。","恒星",MessageBoxButtons.OKCancel,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.OK)return true;
    foreach(string key in ids){
     if(m.cmd=="launch")await OpenWeb(key,false);
     else if(windowsAI.ContainsKey(key))windowsAI[key].Close();
    }
    return false;
   }
   string idAI=m.id??"";
   bool web=accounts.web.ContainsKey(idAI);
   if(web&&m.cmd=="logout"){await OpenWeb(idAI,true);return true;}
   if(web&&m.cmd=="browser"){System.Diagnostics.Process.Start(sites[accounts.web[idAI]]);return true;}
   if(m.cmd!="addWeb"&&!web&&!(m.cmd=="rename"&&p!=null&&IsWorkBuddy(p.id)))return false;
   var next=wire.Deserialize<AccountBook>(wire.Serialize(accounts));
   if(m.cmd=="addWeb"||m.cmd=="rename"){
    if(String.IsNullOrWhiteSpace(m.name)||m.name.Length>40)throw new Exception("请输入 1 至 40 个字符。");
    if(m.cmd=="addWeb"){
     if(!sites.ContainsKey(m.source))throw new Exception("请选择支持的平台。");
     idAI=Guid.NewGuid().ToString("N");next.web[idAI]=m.source;
    }
    next.alias[idAI]=m.name.Trim();
   }else if(m.cmd=="remove"){
    if(terminals.ContainsKey(idAI))throw new Exception("请先关闭对应终端。");
    if(windowsAI.ContainsKey(idAI)||clearing.Contains(idAI))throw new Exception("请先关闭这个网页窗口。");
    if(!next.trash.Contains(idAI))next.trash.Add(idAI);
   }else if(m.cmd=="restore")next.trash.Remove(idAI);
   else return false;
   SaveAccounts(next);
   if(m.cmd=="addWeb"){
    PushState();Emit(new{type="created",id=idAI});await OpenWeb(idAI,false);
   }
   return true;
  }

  // Remote pages never inherit the local scene's bridge or its data directory.
  async Task OpenWeb(string id,bool logout){
   if(accounts.web[id]==ClaudeCode){if(!logout)StartClaude(id);return;}
   if(clearing.Contains(id))throw new Exception("此会话正在退出。");
   Form existing;
   if(windowsAI.TryGetValue(id,out existing)){
    if(!logout){existing.WindowState=FormWindowState.Normal;existing.Activate();return;}
    existing.Close();
    if(!existing.IsDisposed)throw new Exception("请先关闭网页窗口。");
   }
   string provider=accounts.web[id],url=sites[provider],caption=provider+" · "+accounts.alias[id];
   var form=new Form{Width=1150,Height=800,Text=caption,Icon=Icon,StartPosition=FormStartPosition.CenterScreen};
   var view=new WebView2{Dock=DockStyle.Fill};
   var bar=new FlowLayoutPanel{Dock=DockStyle.Top,Height=36,AutoSize=true};
   var read=new Button{Text="读取账号提示",AutoSize=true,Enabled=false};
   var status=new Label{Text="仅检查官网的账号按钮",AutoSize=true,Padding=new Padding(4,7,0,0)};
   bar.Controls.Add(read);bar.Controls.Add(status);form.Controls.Add(view);form.Controls.Add(bar);
   try{
    if(logout){clearing.Add(id);PushState();form.CreateControl();var handle=view.Handle;}
    else{
     windowsAI[id]=form;
     form.FormClosed+=delegate{windowsAI.Remove(id);hints.Remove(id);PushState();};
     form.Show(this);PushState();
    }
    var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(Path.GetDirectoryName(config),"ai-web",id));
    if(form.IsDisposed)return;
    await view.EnsureCoreWebView2Async(env);
    if(form.IsDisposed)return;
    var core=view.CoreWebView2;
    core.Settings.IsWebMessageEnabled=false;core.Settings.AreHostObjectsAllowed=false;
    core.Settings.IsPasswordAutosaveEnabled=false;core.Settings.IsGeneralAutofillEnabled=false;
    if(logout){
     await core.Profile.ClearBrowsingDataAsync(CoreWebView2BrowsingDataKinds.AllSite);
     hints.Remove(id);Emit(new{type="notice",text="已清除此独立窗口的本地登录会话。"});return;
    }
    var host=new Uri(url).Host;
    core.NewWindowRequested+=(sender,e)=>{e.Handled=true;status.Text="弹窗已拦截，如需第三方登录可使用系统浏览器。";};
    core.NavigationStarting+=(sender,e)=>{
     Uri uri;
     if(!Uri.TryCreate(e.Uri,UriKind.Absolute,out uri)||uri.Scheme!="https"){e.Cancel=true;return;}
     read.Enabled=false;hints.Remove(id);PushState();form.Text=caption+"    |    "+uri.IdnHost;status.Text=uri.IdnHost;
    };
    core.NavigationCompleted+=delegate{read.Enabled=core.Source.StartsWith("https://"+host+"/",StringComparison.OrdinalIgnoreCase);};
    read.Click+=async delegate{
     try{
      if(!read.Enabled)return;
      string js=@"(()=>{if(location.origin!=='https://"+host+@"')return '';
       for(const b of document.querySelectorAll('button[aria-label],[role=button][aria-label],a[aria-label]')){
        const s=b.getAttribute('aria-label').trim();
        if(/^(?:(?:google|microsoft)\s*)?(?:account|profile|账号|帐号|账户|个人资料)\s*[:：]\s*.+/iu.test(s)&&s.length<=140)return s;
       }return ''})()";
      string label=wire.Deserialize<string>(await core.ExecuteScriptAsync(js));
      if(form.IsDisposed||!read.Enabled)return;
      if(String.IsNullOrWhiteSpace(label)){hints.Remove(id);status.Text="未找到公开账号标签，可在恒星手动命名。";}
      else{hints[id]=label;status.Text=label+"（页面提示，未核验）";}
      PushState();
     }catch(Exception){if(!form.IsDisposed)status.Text="读取失败，请在官网查看账号。";}
    };
    core.Navigate(url);
   }catch(Exception){
    form.Dispose();windowsAI.Remove(id);
    throw new Exception(logout?"未能清除本地会话，请重试。":"无法打开独立网页窗口，请检查 WebView2。");
   }finally{if(logout){form.Dispose();clearing.Remove(id);}PushState();}
  }
 }
}

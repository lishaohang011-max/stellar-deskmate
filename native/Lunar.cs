using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace CodexDeskmate {
 public sealed partial class ManagerForm {
  const string Origin="https://desk.invalid/index.html";
  WebView2 scene;
  readonly List<Control> classicControls=new List<Control>();
  void SetClassicVisible(bool show){
   SuspendLayout();
   foreach(Control c in classicControls)c.Visible=show;
   ResumeLayout(true);
  }
  bool pageReady,full;
  FormWindowState savedState;
  System.Drawing.Rectangle savedBounds;
  readonly JavaScriptSerializer wire=new JavaScriptSerializer{MaxJsonLength=64000000};
  string exportText;
  volatile int generation;
  string Preference {get{return Path.Combine(Path.GetDirectoryName(config),"manager-view.txt");}}
  partial void SetupScene(){
   FormClosing+=delegate(object sender,FormClosingEventArgs e){
    if(activityRunning&&e.CloseReason==CloseReason.UserClosing){
     e.Cancel=true;MessageBox.Show(this,"接续任务正在运行，请先完成或停止。","恒星");
    }
   };
   foreach(Control c in Controls)classicControls.Add(c);
   var swap=new ToolStripMenuItem("切换月面／经典界面");
   swap.Click+=delegate{if(activityRunning)return;if(scene==null)OpenScene();else HideScene(true);};
   trayMenuHost.Items.Insert(1,swap);
   if(!File.Exists(Preference)||File.ReadAllText(Preference)!="classic"){
    SetClassicVisible(false);
    Shown+=delegate{OpenScene();};
   }
   VisibleChanged+=delegate{PauseScene();};
   FormClosed+=delegate{if(scene!=null)scene.Dispose();};
  }
  async void PauseScene(){
   var view=scene;
   if(view==null||!pageReady)return;
   try{
    if(Visible){view.CoreWebView2.Resume();view.Visible=true;PushState();}
    else{view.Visible=false;await view.CoreWebView2.TrySuspendAsync();}
   }catch(Exception){}
  }
  void Remember(string value){
   try{File.WriteAllText(Preference,value);}catch(IOException){}catch(UnauthorizedAccessException){}
  }
  void ToggleFull(){
   if(!full){
    savedState=WindowState;savedBounds=WindowState==FormWindowState.Normal?Bounds:RestoreBounds;
    WindowState=FormWindowState.Normal;FormBorderStyle=FormBorderStyle.None;
    Bounds=Screen.FromControl(this).Bounds;full=true;
   }else{
    FormBorderStyle=FormBorderStyle.Sizable;Bounds=savedBounds;WindowState=savedState;full=false;
   }
   Emit(new{type="full",active=full});
  }
  void HideScene(bool remember){
   if(full)ToggleFull();
   if(remember)Remember("classic");
   pageReady=false;generation++;exportText=null;
   var old=scene;scene=null;
   if(old!=null){Controls.Remove(old);old.Dispose();}
   SetClassicVisible(true);
   Native.StyleCaption(Handle,dark,canvas,ink);Render();
  }
  async void OpenScene(){
   if(scene!=null||IsDisposed)return;
   var view=new WebView2{Dock=DockStyle.Fill,DefaultBackgroundColor=System.Drawing.Color.FromArgb(7,16,20)};
   SetClassicVisible(false);
   scene=view; Controls.Add(view);view.BringToFront();
   Native.StyleCaption(Handle,true,System.Drawing.Color.FromArgb(7,16,20),System.Drawing.Color.White);
   try{
    var folder=Path.Combine(root,"native","lunar");
    if(!File.Exists(Path.Combine(folder,"index.html")))throw new FileNotFoundException();
    var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(Path.GetDirectoryName(config),"lunar-webview"));
    if(scene!=view||IsDisposed)return;
    await view.EnsureCoreWebView2Async(env);
    if(scene!=view||IsDisposed)return;
    var core=view.CoreWebView2;
    core.Settings.AreDevToolsEnabled=false;
    core.Settings.AreDefaultContextMenusEnabled=false;
    core.Settings.AreBrowserAcceleratorKeysEnabled=false;
    core.Settings.AreHostObjectsAllowed=false;
    core.Settings.IsZoomControlEnabled=false;
    core.Settings.IsStatusBarEnabled=false;
    core.Settings.IsPasswordAutosaveEnabled=false;
    core.Settings.IsGeneralAutofillEnabled=false;
    core.SetVirtualHostNameToFolderMapping("desk.invalid",folder,CoreWebView2HostResourceAccessKind.Deny);
    core.NavigationStarting+=(sender,e)=>{if(e.Uri!=Origin)e.Cancel=true;};
    core.NewWindowRequested+=(sender,e)=>{e.Handled=true;};
    core.PermissionRequested+=(sender,e)=>{e.State=CoreWebView2PermissionState.Deny;};
    core.WebMessageReceived+=(sender,e)=>{
     if(e.Source!=Origin||scene!=view)return;
     string payload=e.WebMessageAsJson;
     if(payload.Length<150000)PostUI(()=>{if(scene==view)HandleScene(payload);});
    };
    core.Navigate(Origin);
    await Task.Delay(9000);
    if(!IsDisposed&&scene==view&&!pageReady)HideScene(false);
   }catch(Exception){if(!IsDisposed&&scene==view){HideScene(false);footer.Text="月面界面加载失败，已切回经典界面。";}}
  }
  void Emit(object data){
   if(scene!=null&&pageReady&&!IsDisposed&&!scene.IsDisposed)
    try{scene.CoreWebView2.PostWebMessageAsJson(wire.Serialize(data));}catch(InvalidOperationException){}
  }
  string openAfterAdd;
  partial void PushState(){
   if(!pageReady)return;
   LoadAccounts();
   var rows=new List<object>();
   foreach(Profile r in profiles){
    LoginInfo l;loginStatus.TryGetValue(r.id,out l);
    bool buddy=IsWorkBuddy(r.id);
    string name=buddy||l==null||String.IsNullOrWhiteSpace(l.nickname)||!r.name.StartsWith("账号 ")&&r.name!="主账号 A"?r.name:l.nickname;
    string alias;
    if(buddy&&accounts.alias.TryGetValue(r.id,out alias))name=alias;
    string previous;
    string identity=buddy||l==null?null:String.IsNullOrWhiteSpace(l.nickname)?l.email:l.nickname;
    rows.Add(new{id=r.id,name=name,label=name,identity=identity,lastName=l!=null&&l.status=="待登录"&&lastNames.TryGetValue(r.id,out previous)?previous:null,email=buddy&&name!=r.name?r.name:l==null?null:l.email,buddy=buddy,removed=removed.Contains(r.id),starting=pendingBuddy.ContainsKey(r.id),
     state=pendingBuddy.ContainsKey(r.id)?"正在加载…":slowBuddy.Contains(r.id)?(r.Pid==0?"启动超时":"就绪未确认"):r.State,
     login=buddy?r.WorkBuddyStatus:l!=null?LoginLabel(l.status):"待核验",pid=r.Pid,open=r.Window!=IntPtr.Zero,plain=r.Unmanaged});
   }
   AppendWeb(rows);
   bool independent=File.Exists(Path.Combine(Path.GetDirectoryName(config),"independent.flag"));
   Emit(new{type="state",sidebarSync=!independent,independent=independent,providers=sites.Keys,rows=rows,busy=busy,checking=checkingLogin});
   if(openAfterAdd!=null&&!busy&&profiles.Exists(x=>x.id==openAfterAdd)){
    string id=openAfterAdd;openAfterAdd=null;
    Emit(new{type="created",id=id});
    PostUI(()=>Launch(new List<string>{id},true));
   }
  }
  System.Diagnostics.Process activityJob;
  bool activityRunning,stopRequested;
  async Task Activity(Input m){
   if(m.cmd=="activityStop"){
    stopRequested=true;
    if(activityJob!=null&&!activityJob.HasExited)await activityJob.StandardInput.WriteLineAsync("stop");
    return;
   }
   bool run=m.cmd=="activityRun";
   string action=run?"run":m.cmd=="activityIndex"?"index":"watch";
   string expected=null;
   if(run){
    LoginInfo target;
    if(activityRunning||busy||checkingLogin||String.IsNullOrEmpty(m.target)||removed.Contains(m.target)||
       removed.Contains(m.source)||m.source==m.target||!loginStatus.TryGetValue(m.target,out target)||
       target.status!="登录已验证"||String.IsNullOrWhiteSpace(target.email)){
     Emit(new{type="activity",action=action,serial=m.seq,value=new{error="请刷新登录状态，选择已验证的另一个账号。"}});return;
    }
    expected=target.email;
    activityRunning=true;stopRequested=false;
   }
   try{
    var pi=new System.Diagnostics.ProcessStartInfo(python,"-X utf8 -m deskmate.activity --config "+Q(config)+" "+action);
    pi.UseShellExecute=false;pi.CreateNoWindow=true;pi.WorkingDirectory=root;
    pi.RedirectStandardOutput=true;pi.RedirectStandardInput=true;pi.RedirectStandardError=true;
    pi.StandardOutputEncoding=Encoding.UTF8;
    using(var child=System.Diagnostics.Process.Start(pi)){
     if(run)activityJob=child;
     var errors=child.StandardError.ReadToEndAsync();
     if(action!="index"){
      var data=Encoding.UTF8.GetBytes(wire.Serialize(new{source=m.source,id=m.id,target=m.target,expected=expected,
       cwd=m.cwd,revision=m.revision,context=m.context,prompt=m.prompt,write=m.write})+"\n");
      await child.StandardInput.BaseStream.WriteAsync(data,0,data.Length);
      await child.StandardInput.BaseStream.FlushAsync();
     }
     if(!run)child.StandardInput.Close();
     else if(stopRequested)await child.StandardInput.WriteLineAsync("stop");
     string line;bool finished=false;
     while((line=await child.StandardOutput.ReadLineAsync())!=null){
      var obj=wire.Deserialize<Dictionary<string,object>>(line);
      finished=!run||obj.ContainsKey("done")||obj.ContainsKey("error");
      Emit(new{type="activity",action=action,serial=m.seq,value=obj});
     }
     await errors;
     if(!finished)throw new IOException();
    }
   }catch(Exception){
    Emit(new{type="activity",action=action,serial=m.seq,value=new{error="无法确认操作结果，请先核对本地任务记录。"}});
   }finally{if(run){activityJob=null;activityRunning=false;}}
  }
  sealed class Input {
   public string target{get;set;} public string revision{get;set;} public string context{get;set;}
   public string prompt{get;set;} public string cwd{get;set;} public bool write{get;set;}

   public string cmd{get;set;} public string id{get;set;} public string name{get;set;}
   public string[] ids{get;set;} public int seq{get;set;} public string source{get;set;}
  }
  async void HandleScene(string payload){
   Input m=null;
   try{
    m=wire.Deserialize<Input>(payload);if(m==null)return;
    if(m.cmd=="activityIndex"||m.cmd=="activityWatch"||m.cmd=="activityRun"||m.cmd=="activityStop"){
     await Activity(m);return;
    }
    if(activityRunning&&(m.cmd=="classic"||m.cmd=="logout"||m.cmd=="remove"||m.cmd=="login")){
     Emit(new{type="error",text="请先等待接续完成或停止接续。"});return;
    }
    if(m.cmd=="ready"){pageReady=true;Remember("lunar");PushState();if(!Visible)PauseScene();return;}
    if(m.cmd=="classic"){HideScene(true);return;}
    if(m.cmd=="full"){ToggleFull();return;}
    if(m.cmd=="clear"){generation++;exportText=null;return;}
    if(m.cmd=="refresh"||m.cmd=="verify"){RefreshProfiles();if(m.cmd=="verify")RefreshLogin();PushState();return;}
    if(m.cmd=="tasks"||m.cmd=="sources"||m.cmd=="preview"||m.cmd=="save"||m.cmd=="import"){
     await LibraryAction(m);return;
    }
    if(busy){Emit(new{type="error",text="操作正在进行，请稍候。"});return;}
    var p=profiles.Find(x=>x.id==m.id);
    var ids=new List<string>();
    foreach(string id in m.ids??new string[0])if(!removed.Contains(id)&&profiles.Exists(x=>x.id==id)&&!ids.Contains(id))ids.Add(id);
    if(await AccountAction(m,p)){PushState();return;}
    switch(m.cmd){
     case "syncProjects":case "verifyProjects":
      string message="";
      Work(delegate{
       if(m.cmd=="syncProjects"){
        var report=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(
         Run(python,"-X utf8 -m deskmate.sidebar --config "+Q(config)+" --apply",true));
        message=report.ContainsKey("projects")?"本地项目库已核对，共 "+report["projects"]+" 个项目。":"当前不足两个可同步的 Codex 配置。";
       }
       try{
        string actual=Run(WindowsPowerShell(),"-NoProfile -File "+Q(Path.Combine(root,"scripts","Check-Sidebar.ps1"))+" -Config "+Q(config)+" -Python "+Q(python),true).Trim();
        message+="\n\n"+(actual.Length==0?"未找到可核对的 Codex 窗口。":actual);
       }catch(Exception){message+="\n\n无法核对当前窗口，请确认已展开 Codex 左侧项目栏。";}
      },delegate{Emit(new{type="sidebarReport",text=message.Trim()});});
      break;
     case "windowsUser":LaunchWorkBuddyAsUser();break;
     case "minimize":
      uint owner;
      if(p!=null&&p.Window!=IntPtr.Zero&&Native.GetWindowThreadProcessId(p.Window,out owner)!=0&&owner==p.Pid)Native.ShowWindow(p.Window,6);
      break;
     case "audit":ShowProcesses(t=>Emit(new{type="report",text=t}));break;
     case "launch":if(Visible&&ids.Count>0)Launch(ids);break;
     case "restartBuddy":
      if(p!=null&&IsWorkBuddy(p.id)&&!removed.Contains(p.id)&&p.Pid>0)
       CloseAccounts(false,new HashSet<string>{p.id},true);
      break;
     case "closePlain":ClosePlainKeepingLogin(p);break;
     case "close":if(ids.Count>0)CloseAccounts(false,new HashSet<string>(ids));break;
     case "login":if(p!=null&&!IsWorkBuddy(p.id)&&!removed.Contains(p.id))Launch(new List<string>{p.id},true);break;
     case "add":case "rename":
      if(String.IsNullOrWhiteSpace(m.name)||m.name.Length>40)return;
      if(m.cmd=="add"){
       string newId=null;
       Work(delegate{newId=new JavaScriptSerializer().Deserialize<Profile>(Registry("add","--name "+Q(m.name))).id;},delegate{openAfterAdd=newId;});
      }
      else if(p!=null&&!IsWorkBuddy(p.id))Work(delegate{Registry("rename","--profile "+Q(p.id)+" --name "+Q(m.name));});
      break;
     case "remove":case "restore":
      if(p==null)return;
      var next=new HashSet<string>(removed);if(m.cmd=="remove")next.Add(p.id);else next.Remove(p.id);
      SaveRemovedAccounts(next);if(!IsWorkBuddy(p.id))RefreshLogin();break;
    }
    PushState();
   }catch(Exception ex){
    Emit(new{type=m!=null&&m.seq>0?"failure":"error",seq=m!=null&&m.seq>0?(int?)m.seq:null,text=ex.Message.Length<160?ex.Message:"未能完成操作，请检查来源或重试。"});
   }
  }
  async Task LibraryAction(Input m){
   int seq=m.seq;
   if(m.cmd=="save"){
    if(String.IsNullOrEmpty(exportText)||generation!=seq)return;
    using(var dialog=new SaveFileDialog{Filter="Markdown 文件|*.md",FileName="聊天接续资料.md",OverwritePrompt=false}){
     if(dialog.ShowDialog(this)!=DialogResult.OK)return;
     using(var stream=new FileStream(dialog.FileName,FileMode.CreateNew,FileAccess.Write))
     using(var writer=new StreamWriter(stream,new UTF8Encoding(false)))writer.Write(exportText);
     Emit(new{type="saved",seq=seq});
    }
    return;
   }
   if(m.cmd=="import"){
    using(var picker=new OpenFileDialog{Filter="聊天资料|*.md;*.txt;*.json",CheckFileExists=true}){
     if(picker.ShowDialog(this)!=DialogResult.OK)return;
     string path=picker.FileName;await Task.Run(()=>Library<string>("import",path));
    }
   }
   generation=seq;exportText=null;
   if(m.cmd=="sources"||m.cmd=="import"){
    var sources=await Task.Run(()=>Library<List<LibrarySource>>("sources"));
    if(generation!=seq)return;
    var items=new List<object>();
    foreach(var src in sources)items.Add(new{id=src.id,label=src.platform+"  /  "+TaskSourceLabel(src)+"  "+src.account});
    Emit(new{type="sources",seq=seq,items=items,selected=m.cmd=="import"?"imported":null});
   }else if(m.cmd=="tasks"){
    var items=await Task.Run(()=>Library<List<LibraryTask>>("list",m.source));
    if(generation==seq)Emit(new{type="tasks",seq=seq,items=items});
   }else if(m.cmd=="preview"&&m.ids!=null&&m.ids.Length>0&&m.ids.Length<=12){
    string result=await Task.Run(()=>{
     var parts=new List<string>();int len=0;
     foreach(string id in m.ids){
      if(generation!=seq)return "";
      string content=Library<string>("preview",m.source,id);
      len+=content.Length;if(len>8*1024*1024)throw new InvalidOperationException("内容过长，请减少选择。");
      parts.Add(content);
     }
     return String.Join("\n\n---\n\n",parts);
    });
    if(generation!=seq)return;
    exportText=result;
    Emit(new{type="preview",seq=seq,text=result.Length>80000?result.Substring(0,80000)+"\n… 仅预览前 8 万字符，导出保留全文。":result});
   }
  }
 }
}

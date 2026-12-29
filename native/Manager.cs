using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Management;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace CodexDeskmate {
 public sealed class Profile {
  public string id {get;set;} public string name {get;set;} public string home {get;set;}
  public string app {get;set;} public string electronData {get;set;} public bool loginConfigured {get;set;}
  public int Pid; public long Started; public IntPtr Window; public string State;
  public bool SyncConnected,Unmanaged;
  public string WorkBuddyIdentity;
  public string WorkBuddyStatus;
 }
 public sealed class SyncRuntime {
  public int pid {get;set;}
  public string[] connectedProfiles {get;set;}
 }
 public sealed class LoginInfo {
  public string status {get;set;}
  public string email {get;set;}
  public string nickname {get;set;}
 }
 public sealed class LibraryTask {
  public string id {get;set;}
  public string title {get;set;}
  public override string ToString(){return title;}
 }
 public sealed class LibrarySource {
  public string id {get;set;}
  public string platform {get;set;}
  public string account {get;set;}
  public bool readable {get;set;}
  public string Label;
  public override string ToString(){return Label??platform;}
 }
 sealed class SourcePicker : ComboBox {
  public void RefreshLabels(){RefreshItems();}
 }
 sealed class AnimationPanel : Panel {
  public AnimationPanel(){DoubleBuffered=true;}
 }
 public static class TaskbarGroup {
  [StructLayout(LayoutKind.Sequential,Pack=4)] struct Key {public Guid fmt;public uint id;}
  [StructLayout(LayoutKind.Explicit,Size=24)] struct Value {
   [FieldOffset(0)] public ushort type;
   [FieldOffset(8)] public IntPtr ptr;
  }
  [ComImport,Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface Store {
   void Count(out uint n);
   void At(uint i,out Key key);
   void Get(ref Key key,out Value value);
   void Set(ref Key key,ref Value value);
   void Commit();
  }
  [DllImport("shell32.dll",PreserveSig=false)]
  static extern void SHGetPropertyStoreForWindow(IntPtr hwnd,ref Guid iid,[MarshalAs(UnmanagedType.Interface)] out Store store);
  [DllImport("ole32.dll")] static extern int PropVariantClear(ref Value value);
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)]
  static extern int GetApplicationUserModelId(IntPtr process,ref uint length,StringBuilder id);
  public static string ProcessId(int pid){
   using(var p=Process.GetProcessById(pid)){
    uint size=256;var id=new StringBuilder((int)size);
    return GetApplicationUserModelId(p.Handle,ref size,id)==0?id.ToString():null;
   }
  }
  public static string WindowId(IntPtr h,string wanted){
   var key=new Key{fmt=new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"),id=5};
   Guid iid=typeof(Store).GUID;Store store;
   SHGetPropertyStoreForWindow(h,ref iid,out store);
   try{
    Value v;store.Get(ref key,out v);
    string old;
    try{old=v.type==31?Marshal.PtrToStringUni(v.ptr):null;}finally{PropVariantClear(ref v);}
    if(!String.IsNullOrEmpty(wanted)&&old!=wanted){
     v=new Value{type=31,ptr=Marshal.StringToCoTaskMemUni(wanted)};
     try{store.Set(ref key,ref v);store.Commit();}finally{PropVariantClear(ref v);}
    }
    return old;
   }finally{Marshal.ReleaseComObject(store);}
  }
 }
 public static class Native {
  public delegate bool EnumCallback(IntPtr h,IntPtr p);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumCallback fn,IntPtr p);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
  [DllImport("user32.dll")] public static extern IntPtr GetLastActivePopup(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr h,int n);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h,int n);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(string cls,string title);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr window,int attribute,ref int value,int size);
  public static void StyleCaption(IntPtr window,bool dark,Color background,Color text){
   // DWMWA_COLOR_NONE suppresses the system's visible frame border.
   int mode=dark?1:0,caption=ColorTranslator.ToWin32(background),foreground=ColorTranslator.ToWin32(text),edge=unchecked((int)0xfffffffe);
   DwmSetWindowAttribute(window,20,ref mode,4);
   DwmSetWindowAttribute(window,34,ref edge,4);
   DwmSetWindowAttribute(window,35,ref caption,4);
   DwmSetWindowAttribute(window,36,ref foreground,4);
  }
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr h,int msg,IntPtr w,string text);
  [DllImport("shell32.dll",CharSet=CharSet.Unicode)] static extern IntPtr CommandLineToArgvW(string command,out int count);
  [DllImport("kernel32.dll")] static extern IntPtr LocalFree(IntPtr memory);
  static string DataDirectory(string command){int count;IntPtr memory=CommandLineToArgvW(command,out count);if(memory==IntPtr.Zero)return null;try{
    for(int i=1;i<count;i++){string arg=Marshal.PtrToStringUni(Marshal.ReadIntPtr(memory,i*IntPtr.Size));
     if(arg.StartsWith("--user-data-dir=",StringComparison.OrdinalIgnoreCase))return arg.Substring(16);
     if(String.Equals(arg,"--user-data-dir",StringComparison.OrdinalIgnoreCase)&&i+1<count)return Marshal.PtrToStringUni(Marshal.ReadIntPtr(memory,(i+1)*IntPtr.Size));
    }return null;
   }finally{LocalFree(memory);}}
  public static bool DataDirectoryMatches(string command,string expected){try{string actual=DataDirectory(command);return actual!=null&&String.Equals(Path.GetFullPath(actual).TrimEnd('\\','/'),Path.GetFullPath(expected).TrimEnd('\\','/'),StringComparison.OrdinalIgnoreCase);}catch{return false;}}
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h,StringBuilder buffer,int size);
  public static long StartedAt(int pid){
   try{using(var p=Process.GetProcessById(pid))return p.StartTime.ToUniversalTime().Ticks;}catch(Exception){return 0;}
  }
  public static IntPtr VisibleWindow(int pid) {
   IntPtr found=IntPtr.Zero;
   EnumWindows(delegate(IntPtr h,IntPtr p) { uint id;GetWindowThreadProcessId(h,out id);
    if(id==(uint)pid && IsWindowVisible(h)){found=h;return false;}return true;
   },IntPtr.Zero);return found;
  }
 }
 public sealed class SmoothGrid : DataGridView {
  public SmoothGrid(){DoubleBuffered=true;}
 }
 public sealed partial class ManagerForm : Form {
  partial void SetupScene();
  partial void PushState();
  ContextMenuStrip trayMenuHost;
  readonly string config,root,python; readonly JavaScriptSerializer json=new JavaScriptSerializer();
  Color ink,muted,accent,border,rail,canvas,paper,control,hover,selection;
  bool dark;
  readonly string themePath;
  readonly CheckBox theme=new CheckBox();
  readonly System.Windows.Forms.Timer loadingTimer=new System.Windows.Forms.Timer();
  readonly Stopwatch animationClock=Stopwatch.StartNew();
  double themeStart=-1,layoutStart=-1,thumbFrom,thumbTo;
  Panel transitionLayer;
  Bitmap transitionImage,transitionTarget;
  bool initialLoading=true;
  readonly DataGridView grid=new SmoothGrid(); readonly TextBox search=new TextBox();
  readonly FlowLayoutPanel cards=new FlowLayoutPanel();
  readonly Button listView=new Button(),cardView=new Button(),stackView=new Button();
  string view="list",cardKey;
  readonly Label footer=new Label(); readonly Button batch=new Button(),add=new Button(),refresh=new Button();
  readonly Button restore=new Button(); readonly ContextMenuStrip restoreMenu=new ContextMenuStrip();
  readonly string removedPath;
  HashSet<string> removed=new HashSet<string>();
  int hoverRow=-1,hoverColumn=-1;
  readonly HashSet<string> selected=new HashSet<string>(); List<Profile> profiles=new List<Profile>();
  Dictionary<string,LoginInfo> loginStatus=new Dictionary<string,LoginInfo>();
  event Action AccountNamesChanged;
  readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer(); bool busy,refreshing,rendering,checkingLogin;
  public ManagerForm(string c,string r,string p) {
   config=c;root=r;python=p;json.MaxJsonLength=16*1024*1024;
   themePath=Path.Combine(Path.GetDirectoryName(config),"manager-theme.txt");
   dark=File.Exists(themePath)&&File.ReadAllText(themePath).Trim()=="dark";
   SetPalette();
   removedPath=Path.Combine(Path.GetDirectoryName(config),"manager-removed.json");
   if(File.Exists(removedPath))removed=new HashSet<string>(json.Deserialize<string[]>(File.ReadAllText(removedPath)));
   Text="恒星 · 账号工作台"; Name="CodexDeskmateManager";StartPosition=FormStartPosition.CenterScreen;
   Size=new Size(1200,710);MinimumSize=new Size(1020,550);BackColor=canvas;
   Font=new Font("Microsoft YaHei UI",10F);AutoScaleMode=AutoScaleMode.Dpi;
   Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
   Panel side=new Panel();side.Dock=DockStyle.Left;side.Width=86;side.BackColor=rail;Controls.Add(side);
   PictureBox brand=new PictureBox();brand.Bounds=new Rectangle(19,22,48,48);brand.Tag="rail";
   using(Image large=Image.FromFile(Path.Combine(root,"native","Stellar.png")))brand.Image=new Bitmap(large);
   brand.SizeMode=PictureBoxSizeMode.Zoom;side.Controls.Add(brand);
   side.Tag="rail";
   Label nav=LabelAt("☷",20,94,46,44,17,true);nav.Tag="selected";nav.AccessibleName="账号管理";nav.TextAlign=ContentAlignment.MiddleCenter;side.Controls.Add(nav);
   Button help=RailButton("?", "使用说明",side,0);help.Click+=delegate{MessageBox.Show(this,"最小化后，单击任务栏右侧或「^」里的恒星图标恢复窗口。点击 × 可退出管理器。\n\n点账号右侧的「启动窗口」打开窗口。\n勾选多个账号，再点「启动所选」，可以一起打开。\n\n首次启动请在官方窗口登录。下次打开同一个实例会沿用登录。","使用说明",MessageBoxButtons.OK,MessageBoxIcon.Information);};
   help.Top=side.ClientSize.Height-64;help.Anchor=AnchorStyles.Left|AnchorStyles.Bottom;
   Panel main=new Panel();main.Dock=DockStyle.Fill;main.Padding=new Padding(32,28,32,22);Controls.Add(main);main.BringToFront();
   Panel header=new Panel();header.Dock=DockStyle.Top;header.Height=92;main.Controls.Add(header);
   Label subtitle=LabelAt("恒星",1,0,220,23,10,false);subtitle.Tag="muted";header.Controls.Add(subtitle);
   header.Controls.Add(LabelAt("账号管理",0,25,300,48,24,true));
   StyleButton(add,"＋ 添加账号",false);add.Bounds=new Rectangle(0,8,122,38);header.Controls.Add(add);add.Click+=delegate{AddAccount();};
   theme.Appearance=Appearance.Button;theme.FlatStyle=FlatStyle.Flat;theme.FlatAppearance.BorderSize=0;
   theme.Bounds=new Rectangle(0,8,65,36);theme.AccessibleName="夜间模式";theme.Cursor=Cursors.Hand;theme.Checked=dark;
   thumbFrom=thumbTo=dark?34:4;
   theme.Paint+=PaintTheme;header.Controls.Add(theme);
   theme.CheckedChanged+=delegate{
    thumbFrom=ThumbPosition();
    thumbTo=theme.Checked?34:4;themeStart=SystemInformation.IsMenuAnimationEnabled?animationClock.Elapsed.TotalSeconds:-1;
    dark=theme.Checked;SetPalette();ApplyTheme(this);Render();
    loadingTimer.Start();
    try{File.WriteAllText(themePath,dark?"dark":"light");}
    catch(IOException error){footer.Text=error.Message;}
    catch(UnauthorizedAccessException error){footer.Text=error.Message;}
   };
   Panel actions=new Panel();actions.Dock=DockStyle.Top;actions.Height=62;main.Controls.Add(actions);actions.BringToFront();
   Button[] views={listView,cardView,stackView};string[] titles={"列表","卡片","叠放"};string[] modes={"list","cards","stack"};
   for(int index=0;index<views.Length;index++){
    Button button=views[index];string mode=modes[index];StyleButton(button,titles[index],false);
    button.Bounds=new Rectangle(index*57,8,54,38);actions.Controls.Add(button);
    button.Click+=delegate{SwitchLayout(mode);};
   }
   StyleButton(batch,"启动所选",false);batch.Bounds=new Rectangle(182,8,142,38);batch.Enabled=false;actions.Controls.Add(batch);
   batch.Click+=delegate{List<string> ids=new List<string>(selected);if(ids.Count>0)Launch(ids);};
   Button workTasks=RailButton("▤","共享任务",side,149);
   workTasks.Click+=delegate{ShowTaskLibrary();};
   StyleRailButton(restore,"↶","已移除账号",side,259);restore.Visible=false;
   restore.Click+=delegate{ShowRemovedAccounts();};
   Panel searchBox=new Panel();searchBox.Tag="paper";searchBox.BackColor=paper;searchBox.Bounds=new Rectangle(0,8,226,38);
   RoundControl(searchBox,36);searchBox.BackColor=control;searchBox.Tag="control";
   Label searchIcon=LabelAt("⌕",10,4,26,28,15,false);searchIcon.Tag="search-icon";searchBox.Controls.Add(searchIcon);
   searchIcon.Click+=delegate{search.Focus();};
   search.BorderStyle=BorderStyle.None;search.Bounds=new Rectangle(38,9,175,24);searchBox.Controls.Add(search);actions.Controls.Add(searchBox);
   search.Tag="control";
   Label placeholder=LabelAt("搜索账号",38,8,174,24,10,false);placeholder.Tag="search-icon";
   placeholder.Click+=delegate{search.Focus();};searchBox.Controls.Add(placeholder);placeholder.BringToFront();
   Action hintSearch=delegate{placeholder.Visible=search.TextLength==0&&!search.Focused;};
   search.AccessibleName="搜索账号";
   search.GotFocus+=delegate{hintSearch();};search.LostFocus+=delegate{hintSearch();};
   search.TextChanged+=delegate{hintSearch();Render();};
   StyleButton(refresh,"刷新状态",false);refresh.Bounds=new Rectangle(0,8,104,38);actions.Controls.Add(refresh);refresh.Click+=delegate{RefreshProfiles();RefreshLogin();};
   Panel bottom=new Panel();bottom.Dock=DockStyle.Bottom;bottom.Height=68;main.Controls.Add(bottom);
   footer.Bounds=new Rectangle(0,13,650,25);footer.Tag="muted";bottom.Controls.Add(footer);
   footer.Paint+=delegate(object sender,PaintEventArgs e){if(busy||initialLoading)PaintDots(e.Graphics,0,4);};
   Button closeSelected=ButtonAt("退出所选实例",0,17,144,36,false);bottom.Controls.Add(closeSelected);
   closeSelected.Click+=delegate{CloseAccounts(false);};
   bottom.Resize+=delegate{closeSelected.Left=bottom.ClientSize.Width-closeSelected.Width;};
   closeSelected.Left=bottom.ClientSize.Width-closeSelected.Width;
   Label hint=LabelAt("共同项目自动同步，登录和额度各自独立。左侧 ≡ 可检查后台进程及内存。",0,40,650,23,9,false);hint.Tag="muted";bottom.Controls.Add(hint);
   grid.Dock=DockStyle.Fill;grid.Name="AccountList";grid.AccessibleName="多开账号列表";grid.BackgroundColor=Color.White;grid.BorderStyle=BorderStyle.None;
   grid.AllowUserToAddRows=false;grid.AllowUserToDeleteRows=false;grid.AllowUserToResizeRows=false;grid.RowHeadersVisible=false;
   grid.SelectionMode=DataGridViewSelectionMode.FullRowSelect;grid.MultiSelect=false;grid.AutoGenerateColumns=false;
   grid.EnableHeadersVisualStyles=false;grid.ColumnHeadersHeight=44;grid.RowTemplate.Height=64;grid.CellBorderStyle=DataGridViewCellBorderStyle.SingleHorizontal;
   grid.GridColor=border;grid.ColumnHeadersBorderStyle=DataGridViewHeaderBorderStyle.None;
   grid.ColumnHeadersDefaultCellStyle.BackColor=Color.FromArgb(241,240,246);grid.ColumnHeadersDefaultCellStyle.ForeColor=muted;
   grid.ColumnHeadersDefaultCellStyle.Font=new Font(Font,FontStyle.Regular);grid.DefaultCellStyle.ForeColor=ink;
   grid.ColumnHeadersDefaultCellStyle.WrapMode=DataGridViewTriState.False;
   grid.AlternatingRowsDefaultCellStyle.BackColor=Color.FromArgb(252,251,254);
   grid.DefaultCellStyle.SelectionBackColor=Color.FromArgb(243,239,252);grid.DefaultCellStyle.SelectionForeColor=ink;
   grid.DefaultCellStyle.Padding=new Padding(8,0,8,0);
   DataGridViewCheckBoxColumn check=new DataGridViewCheckBoxColumn();check.Width=42;check.HeaderText="";grid.Columns.Add(check);
   AddColumn("平台",124);AddColumn("账号名称",210);grid.Columns[2].AutoSizeMode=DataGridViewAutoSizeColumnMode.Fill;
   AddColumn("窗口状态",134);AddColumn("登录状态",150);
   grid.Columns.Add(new DataGridViewButtonColumn{HeaderText="操作",Width=82,FlatStyle=FlatStyle.Flat});
   grid.Columns.Add(new DataGridViewButtonColumn{HeaderText="",Width=52,FlatStyle=FlatStyle.Flat});
   grid.CellPainting+=PaintRowAction;
   grid.CellMouseEnter+=delegate(object sender,DataGridViewCellEventArgs e){if(e.RowIndex>=0&&e.ColumnIndex>=5){hoverRow=e.RowIndex;hoverColumn=e.ColumnIndex;grid.Cursor=Cursors.Hand;grid.InvalidateCell(hoverColumn,hoverRow);}};
   grid.CellMouseLeave+=delegate{if(hoverRow>=0&&hoverRow<grid.Rows.Count)grid.InvalidateCell(hoverColumn,hoverRow);hoverRow=hoverColumn=-1;grid.Cursor=Cursors.Default;};
   grid.CellContentClick+=delegate(object sender,DataGridViewCellEventArgs e){
    if(e.RowIndex<0||e.ColumnIndex<5||busy)return;
    Profile item=(Profile)grid.Rows[e.RowIndex].Tag;
    if(e.ColumnIndex==5)Launch(new List<string>{item.id});
    else RemoveAccount(item,Convert.ToString(grid.Rows[e.RowIndex].Cells[2].Value));
   };
   grid.CellMouseDown+=delegate(object sender,DataGridViewCellMouseEventArgs e){
    if(e.Button==MouseButtons.Right&&e.RowIndex>=0)grid.CurrentCell=grid.Rows[e.RowIndex].Cells[2];
   };
   grid.CurrentCellDirtyStateChanged+=delegate{if(grid.IsCurrentCellDirty)grid.CommitEdit(DataGridViewDataErrorContexts.Commit);};
   grid.CellValueChanged+=delegate(object sender,DataGridViewCellEventArgs e){if(rendering||e.RowIndex<0||e.ColumnIndex!=0)return;DataGridViewRow row=grid.Rows[e.RowIndex];Profile item=(Profile)row.Tag;if(Convert.ToBoolean(row.Cells[0].Value))selected.Add(item.id);else selected.Remove(item.id);UpdateFooter();};
   ContextMenuStrip menu=new ContextMenuStrip();menu.Items.Add("重命名",null,delegate{RenameCurrent();});
   menu.Items.Add("登录／切换账号",null,delegate {
    if(grid.CurrentRow==null)return;
    Profile item=(Profile)grid.CurrentRow.Tag;
    if(IsWorkBuddy(item.id)){Launch(new List<string>{item.id});return;}
    Launch(new List<string>{item.id},true);
   });
   ToolStripItem isolated=menu.Items.Add("用另一 Windows 用户启动 WorkBuddy",null,delegate{LaunchWorkBuddyAsUser();});
   menu.Opening+=delegate{isolated.Visible=grid.CurrentRow!=null&&IsWorkBuddy(((Profile)grid.CurrentRow.Tag).id);};
   menu.Items.Add("收起窗口（任务保留）",null,delegate{if(grid.CurrentRow!=null){Profile item=(Profile)grid.CurrentRow.Tag;if(item.Window!=IntPtr.Zero)Native.ShowWindow(item.Window,6);RefreshProfiles();}});grid.ContextMenuStrip=menu;
   grid.MouseDown+=delegate(object sender,MouseEventArgs e){if(e.Button==MouseButtons.Right){DataGridView.HitTestInfo hit=grid.HitTest(e.X,e.Y);if(hit.RowIndex>=0)grid.CurrentCell=grid.Rows[hit.RowIndex].Cells[2];}};
   main.Controls.Add(grid);
   cards.Dock=DockStyle.Fill;cards.WrapContents=true;cards.AutoScroll=true;cards.Visible=false;
   var resizeDelay=new System.Windows.Forms.Timer{Interval=120};
   cards.Resize+=delegate{if(view!="list"){resizeDelay.Stop();resizeDelay.Start();}};
   resizeDelay.Tick+=delegate{resizeDelay.Stop();if(view!="list")RenderCards();};
   Disposed+=delegate{resizeDelay.Dispose();};
   main.Controls.Add(cards);
   main.Controls.SetChildIndex(grid,0);main.Controls.SetChildIndex(bottom,1);
   main.Controls.SetChildIndex(actions,2);main.Controls.SetChildIndex(header,3);
   main.Controls.SetChildIndex(cards,0);
   Action layout=delegate{add.Left=header.ClientSize.Width-add.Width;theme.Left=add.Left-theme.Width-12;refresh.Left=actions.ClientSize.Width-refresh.Width;searchBox.Left=refresh.Left-searchBox.Width-12;};
   header.Resize+=delegate{layout();};actions.Resize+=delegate{layout();};layout();
   VisibleChanged+=delegate{if(!Visible){timer.Stop();loadingTimer.Stop();}else if(!initialLoading){timer.Start();RefreshProfiles();if(busy)loadingTimer.Start();}};
   var authTimer=new System.Windows.Forms.Timer{Interval=3000};
   authTimer.Tick+=delegate{CheckIdentity(false);};
   Activated+=delegate{CheckIdentity(true);};
   VisibleChanged+=delegate{authTimer.Enabled=Visible;};
   FormClosed+=delegate{authTimer.Dispose();};
   authTimer.Start();
   timer.Interval=30000;timer.Tick+=delegate{
    if(Visible&&Enabled&&!initialLoading)RefreshProfiles(false);
   };timer.Start();Shown+=delegate{footer.Padding=new Padding(33,0,0,0);footer.Text="正在读取账号…";loadingTimer.Start();RefreshProfiles();};
   loadingTimer.Interval=16;loadingTimer.Tick+=Animate;
   ApplyTheme(this);
   var trayMenu=new ContextMenuStrip();
   var tray=new NotifyIcon { Icon=Icon, Text="恒星 · 账号工作台", ContextMenuStrip=trayMenu };
   Action restoreManager=delegate{
    if(!Enabled){Native.SetForegroundWindow(Native.GetLastActivePopup(Handle));return;}
    if(WindowState==FormWindowState.Minimized)Native.ShowWindow(Handle,9);
    if(!Visible)Show();
    Activate();
   };
   tray.MouseClick+=delegate(object sender,MouseEventArgs e){if(e.Button==MouseButtons.Left)restoreManager();};
   trayMenu.Items.Add("显示恒星",null,delegate{restoreManager();});
   trayMenu.Items.Add("检查后台实例",null,delegate{restoreManager();if(Enabled)ShowProcesses();});
   trayMenu.Items.Add("退出管理器",null,delegate{if(Enabled)Close();else restoreManager();});
   Shown+=delegate{tray.Visible=true;};
   Resize+=delegate{if(WindowState==FormWindowState.Minimized&&tray.Visible)Hide();};
   Disposed+=delegate{tray.Dispose();trayMenu.Dispose();};
   var audit=RailButton("≡","检查后台实例",side,204);audit.Click+=delegate{ShowProcesses();};
   ApplyTheme(audit);
   FormClosing+=delegate(object sender,FormClosingEventArgs e){
    if(e.CloseReason!=CloseReason.UserClosing||exitApproved)return;
    if(busy){e.Cancel=true;MessageBox.Show(this,"正在处理操作，请完成后再退出。","恒星");return;}
    if(profiles.Exists(IsSessionApp)){
     if(!Visible)restoreManager();
     var choice=MessageBox.Show(this,"要一起关闭本次启动的应用吗？请先保存任务。\n\n是　请求关闭并检查后台\n否　只退出管理器，保留应用\n取消　继续使用","退出恒星",MessageBoxButtons.YesNoCancel,MessageBoxIcon.Question,MessageBoxDefaultButton.Button3);
     e.Cancel=choice!=DialogResult.No;
     if(choice==DialogResult.Yes)CloseAccounts(true);
    }
   };
   buddyTimer.Tick+=MonitorBuddy;
   FormClosed+=delegate{buddyTimer.Dispose();};
   trayMenuHost=trayMenu;SetupScene();
   FormClosed+=delegate{tray.Visible=false;EndLayoutTransition();timer.Dispose();loadingTimer.Dispose();restoreMenu.Dispose();};
  }
  Label LabelAt(string text,int x,int y,int w,int h,float size,bool bold){Label l=new Label();l.Text=text;l.Bounds=new Rectangle(x,y,w,h);l.ForeColor=ink;l.Font=new Font("Microsoft YaHei UI",size,bold?FontStyle.Bold:FontStyle.Regular);return l;}
  Button ButtonAt(string text,int x,int y,int w,int h,bool primary){Button b=new Button();StyleButton(b,text,primary);b.Bounds=new Rectangle(x,y,w,h);return b;}
  readonly ToolTip tooltips=new ToolTip();
  Button RailButton(string icon,string label,Panel side,int top){Button button=new Button();StyleRailButton(button,icon,label,side,top);return button;}
  void StyleRailButton(Button button,string icon,string label,Panel side,int top){
   button.Text=icon;button.AccessibleName=label;button.Bounds=new Rectangle(20,top,46,44);
   button.Font=new Font(Font.FontFamily,15F);button.FlatStyle=FlatStyle.Flat;button.Tag="rail-button";
   button.FlatAppearance.BorderSize=0;button.Cursor=Cursors.Hand;
   RoundControl(button,18);tooltips.SetToolTip(button,label);side.Controls.Add(button);
  }
  static void RoundControl(Control control,int diameter){
   Action round=delegate{
    if(control.Width<diameter||control.Height<diameter)return;
    using(var path=new GraphicsPath()){
     path.AddArc(0,0,diameter,diameter,180,90);
     path.AddArc(control.Width-diameter,0,diameter,diameter,270,90);
     path.AddArc(control.Width-diameter,control.Height-diameter,diameter,diameter,0,90);
     path.AddArc(0,control.Height-diameter,diameter,diameter,90,90);
     path.CloseFigure();
     var old=control.Region;control.Region=new Region(path);if(old!=null)old.Dispose();
    }
   };
   control.SizeChanged+=delegate{round();};round();
  }
  void PaintRowAction(object sender,DataGridViewCellPaintingEventArgs e){
   if(e.RowIndex<0||e.ColumnIndex<5)return;
   e.PaintBackground(e.ClipBounds,true);
   e.Paint(e.ClipBounds,DataGridViewPaintParts.Border);
   int diameter=36;
   Rectangle box=new Rectangle(e.CellBounds.X+(e.CellBounds.Width-diameter)/2,e.CellBounds.Y+(e.CellBounds.Height-diameter)/2,diameter,diameter);
   bool deleting=e.ColumnIndex==6;
   bool hover=hoverRow==e.RowIndex&&hoverColumn==e.ColumnIndex;
   Color fill=hover?this.hover:control;
   Color text=deleting&&hover?(dark?Color.LightCoral:Color.IndianRed):ink;
   var previous=e.Graphics.SmoothingMode;
   e.Graphics.SmoothingMode=SmoothingMode.AntiAlias;
   using(var brush=new SolidBrush(fill))e.Graphics.FillEllipse(brush,box);
   using(var pen=new Pen(text,1.4F))
   using(var brush=new SolidBrush(text)){
    int x=box.X+box.Width/2,y=box.Y+box.Height/2;
    if(deleting){e.Graphics.DrawRectangle(pen,x-4,y-3,8,9);e.Graphics.DrawLine(pen,x-6,y-6,x+6,y-6);e.Graphics.DrawLine(pen,x-2,y-8,x+2,y-8);}
    else if(Convert.ToString(e.FormattedValue)=="显示窗口"){e.Graphics.DrawRectangle(pen,x-7,y-6,14,10);e.Graphics.DrawLine(pen,x-4,y+7,x+4,y+7);}
    else e.Graphics.FillPolygon(brush,new[]{new Point(x-3,y-6),new Point(x+6,y),new Point(x-3,y+6)});
   }
   e.Graphics.SmoothingMode=previous;
   if(grid.Focused&&grid.CurrentCellAddress.X==e.ColumnIndex&&grid.CurrentCellAddress.Y==e.RowIndex)
    ControlPaint.DrawFocusRectangle(e.Graphics,Rectangle.Inflate(box,-3,-3));
   e.Handled=true;
  }
  void StyleButton(Button b,string text,bool primary){b.Text=text;b.FlatStyle=FlatStyle.Flat;b.Tag=primary?"primary":null;b.FlatAppearance.BorderSize=0;b.Cursor=Cursors.Hand;RoundControl(b,18);}
  void SetPalette(){
   ink=dark?Color.FromArgb(242,241,236):Color.FromArgb(37,38,33);
   muted=dark?Color.FromArgb(179,180,187):Color.FromArgb(101,103,92);
   accent=dark?Color.FromArgb(155,197,168):Color.FromArgb(65,101,79);
   border=dark?Color.FromArgb(55,56,60):Color.FromArgb(228,225,217);
   rail=dark?Color.FromArgb(23,24,26):Color.FromArgb(242,241,236);
   canvas=dark?Color.FromArgb(30,31,33):Color.FromArgb(253,252,249);
   paper=dark?Color.FromArgb(38,39,42):Color.FromArgb(255,254,250);
   control=dark?Color.FromArgb(48,49,53):Color.FromArgb(238,237,230);
   hover=dark?Color.FromArgb(62,64,68):Color.FromArgb(232,230,221);
   selection=dark?Color.FromArgb(48,56,51):Color.FromArgb(234,236,227);
  }
  void ApplyTheme(Control element){
   string kind=element.Tag as string;
   element.ForeColor=kind=="muted"||kind=="search-icon"?muted:ink;
   element.BackColor=kind=="rail"||kind=="rail-button"?rail:kind=="selected"?hover:kind=="control"||kind=="search-icon"?control:
    element is TextBoxBase||element is ComboBox||element is ListBox||kind=="paper"?paper:canvas;
   var button=element as Button;
   if(button!=null){
    button.BackColor=kind=="rail-button"?rail:kind=="primary"?accent:control;
    if(kind=="primary")button.ForeColor=dark?rail:Color.White;
    button.FlatAppearance.BorderColor=border;
    button.FlatAppearance.MouseOverBackColor=hover;button.FlatAppearance.MouseDownBackColor=selection;
   }
   var table=element as DataGridView;
   if(table!=null){
    table.BackgroundColor=canvas;table.GridColor=border;
    table.ColumnHeadersDefaultCellStyle.BackColor=control;table.ColumnHeadersDefaultCellStyle.ForeColor=muted;
    table.ColumnHeadersDefaultCellStyle.SelectionBackColor=control;table.ColumnHeadersDefaultCellStyle.SelectionForeColor=muted;
    table.DefaultCellStyle.BackColor=paper;table.DefaultCellStyle.ForeColor=ink;
    table.AlternatingRowsDefaultCellStyle.BackColor=paper;
    table.DefaultCellStyle.SelectionBackColor=selection;table.DefaultCellStyle.SelectionForeColor=ink;
   }
   foreach(Control child in element.Controls)ApplyTheme(child);
   var form=element as Form;
   if(form!=null)Native.StyleCaption(form.Handle,dark,canvas,ink);
   element.Invalidate();
  }
  void PaintTheme(object sender,PaintEventArgs e){
   e.Graphics.Clear(canvas);
   e.Graphics.SmoothingMode=SmoothingMode.AntiAlias;
   var bounds=new Rectangle(1,3,62,30);
   using(var brush=new SolidBrush(control)){
    e.Graphics.FillEllipse(brush,bounds.X,bounds.Y,30,30);
    e.Graphics.FillRectangle(brush,bounds.X+15,bounds.Y,bounds.Width-30,30);
    e.Graphics.FillEllipse(brush,bounds.Right-30,bounds.Y,30,30);
   }
   int left=(int)Math.Round(ThumbPosition());
   using(var brush=new SolidBrush(dark?hover:paper))e.Graphics.FillEllipse(brush,left,5,26,26);
   double amount=themeStart<0?1:Progress(themeStart,.29);
   DrawPixels(e.Graphics,left,dark,amount,true);
   if(amount<1)DrawPixels(e.Graphics,left,!dark,1-amount,false);
   if(theme.Focused){
    using(var pen=new Pen(accent)){
     e.Graphics.DrawArc(pen,bounds.X,bounds.Y,30,30,90,180);
     e.Graphics.DrawArc(pen,bounds.Right-30,bounds.Y,30,30,270,180);
     e.Graphics.DrawLine(pen,bounds.X+15,bounds.Y,bounds.Right-15,bounds.Y);
     e.Graphics.DrawLine(pen,bounds.X+15,bounds.Bottom,bounds.Right-15,bounds.Bottom);
    }
   }
  }
  static readonly string[] Moon={"001100010","011000111","111000010","111000000","111000000","111100010","111111110","011111100","001111000"};
  static readonly string[] Sun={"000010000","010010010","001111100","001111100","111111111","001111100","001111100","010010010","000010000"};
  void DrawPixels(Graphics graphics,int left,bool moon,double amount,bool incoming){
   string[] pattern=moon?Moon:Sun;
   using(var brush=new SolidBrush(Color.FromArgb((int)(amount*255),moon?Color.WhiteSmoke:Color.FromArgb(132,97,36)))){
    for(int y=0;y<9;y++)for(int x=0;x<9;x++){
     if(pattern[y][x]!='1')continue;
     double spread=(1-amount)*(incoming?5:8);
     float px=(float)(left+4+x*2+(x-4)*spread/4);
     float py=(float)(9+y*2+(y-4)*spread/4);
     graphics.FillRectangle(brush,px,py,2,2);
    }
   }
  }
  double Progress(double started,double duration){return Math.Min(1,Math.Max(0,(animationClock.Elapsed.TotalSeconds-started)/duration));}
  double ThumbPosition(){
   if(themeStart<0)return thumbTo;
   double p=1-Math.Pow(1-Progress(themeStart,.29),3);
   return thumbFrom+(thumbTo-thumbFrom)*p;
  }
  void Animate(object sender,EventArgs e){
   if(busy||initialLoading)footer.Invalidate();
   if(themeStart>=0){
    if(Progress(themeStart,.29)>=1)themeStart=-1;
    theme.Invalidate();
   }
   if(layoutStart>=0){
    if(Progress(layoutStart,.26)>=1)EndLayoutTransition();
    else transitionLayer.Invalidate();
   }
   StopAnimationIfIdle();
  }
  void StopAnimationIfIdle(){if(!busy&&!initialLoading&&themeStart<0&&layoutStart<0)loadingTimer.Stop();}
  static Bitmap Snapshot(Control control){
   var bitmap=new Bitmap(control.Width,control.Height);
   control.DrawToBitmap(bitmap,new Rectangle(Point.Empty,control.Size));
   return bitmap;
  }
  void SwitchLayout(string mode){
   if(mode==view)return;
   EndLayoutTransition();
   Control previous=view=="list"?(Control)grid:cards;
   bool animate=SystemInformation.IsMenuAnimationEnabled&&previous.Width>0&&previous.Height>0&&previous.Width*previous.Height<380000;
   if(animate)transitionImage=Snapshot(previous);
   view=mode;Render();
   if(!animate)return;
   Control current=view=="list"?(Control)grid:cards;
   if(current.Width<1||current.Height<1){EndLayoutTransition();return;}
   transitionTarget=Snapshot(current);
   transitionLayer=new AnimationPanel{Bounds=current.Bounds,Anchor=current.Anchor,BackColor=canvas};
   transitionLayer.Paint+=delegate(object sender,PaintEventArgs e){
    double progress=1-Math.Pow(1-Progress(layoutStart,.26),3);
    Rectangle target=transitionLayer.ClientRectangle;
    target.Offset(0,(int)(12*(1-progress)));
    e.Graphics.DrawImage(transitionTarget,target);
    using(var opacity=new ImageAttributes()){
     opacity.SetColorMatrix(new ColorMatrix{Matrix33=(float)(1-progress)});
     target.Offset(0,-12);
     e.Graphics.DrawImage(transitionImage,target,0,0,transitionImage.Width,transitionImage.Height,GraphicsUnit.Pixel,opacity);
    }
   };
   layoutStart=animationClock.Elapsed.TotalSeconds;
   current.Parent.Controls.Add(transitionLayer);transitionLayer.BringToFront();loadingTimer.Start();
  }
  void EndLayoutTransition(){
   layoutStart=-1;
   if(transitionLayer!=null){transitionLayer.Dispose();transitionLayer=null;}
   if(transitionImage!=null){transitionImage.Dispose();transitionImage=null;}
   if(transitionTarget!=null){transitionTarget.Dispose();transitionTarget=null;}
  }
  void PaintDots(Graphics graphics,int left,int top){
   double angle=animationClock.Elapsed.TotalSeconds*4;
   double first=2.5+Math.Cos(angle)*2.1,second=2.5+Math.Cos(angle+2.1)*2.1;
   for(int y=0;y<3;y++)for(int x=0;x<6;x++){
    double strength=Math.Max(Math.Exp(-(Math.Pow(x-first,2)+Math.Pow(y-1+Math.Sin(angle),2))/2),
                             Math.Exp(-(Math.Pow(x-second,2)+Math.Pow(y-1-Math.Sin(angle),2))/2));
    float size=(float)(1.4+strength*2.3);
    using(var brush=new SolidBrush(Color.FromArgb(35+(int)(strength*200),accent)))
     graphics.FillEllipse(brush,left+x*5+(4-size)/2,top+y*5+(4-size)/2,size,size);
   }
  }
  void FinishInitialLoad(){
   if(!initialLoading)return;
   initialLoading=false;
   if(!busy){StopAnimationIfIdle();footer.Padding=Padding.Empty;}
  }
  void AddColumn(string name,int width){DataGridViewTextBoxColumn c=new DataGridViewTextBoxColumn();c.HeaderText=name;c.Width=width;c.ReadOnly=true;c.SortMode=DataGridViewColumnSortMode.NotSortable;grid.Columns.Add(c);}
  static string Q(string value){StringBuilder b=new StringBuilder("\"");int slash=0;foreach(char c in value){if(c=='\\'){slash++;continue;}if(c=='"'){b.Append('\\',slash*2+1);b.Append(c);}else{b.Append('\\',slash);b.Append(c);}slash=0;}b.Append('\\',slash*2);b.Append('"');return b.ToString();}
  void PostUI(Action callback){
   try{if(!IsDisposed&&IsHandleCreated)BeginInvoke((Action)delegate{if(!IsDisposed)callback();});}catch(InvalidOperationException){}
  }
  string Run(string file,string args,bool capture){ProcessStartInfo info=new ProcessStartInfo(file,args);info.UseShellExecute=false;info.CreateNoWindow=true;info.WindowStyle=ProcessWindowStyle.Hidden;info.WorkingDirectory=root;
   // A PowerShell 7 parent can poison Windows PowerShell 5 module discovery.
   // Let the child host build its own module path rather than inheriting it.
   if(!capture||file.EndsWith("powershell.exe",StringComparison.OrdinalIgnoreCase))info.EnvironmentVariables.Remove("PSModulePath");
   info.RedirectStandardOutput=capture;info.RedirectStandardError=capture;if(capture){info.StandardOutputEncoding=Encoding.UTF8;info.StandardErrorEncoding=Encoding.UTF8;}
   using(Process p=Process.Start(info)){var output=capture?p.StandardOutput.ReadToEndAsync():null;var error=capture?p.StandardError.ReadToEndAsync():null;
    if(!p.WaitForExit(60000))throw new Exception("操作超时，请先检查应用窗口，避免重复启动。");
    if(p.ExitCode!=0)throw new Exception(capture?error.Result:args.Contains("Start-WorkBuddy.ps1")?"WorkBuddy 未启动。请核对安装快捷方式、实例目录或是否已经在运行。":"未能启动。请刷新状态，批量启动前可分别点「显示窗口」核对登录。");return capture?output.Result:"";}
  }
  string Registry(string command,string extra){return Run(python,"-X utf8 -m deskmate.manager "+command+" --config "+Q(config)+" "+extra,true);}
  Dictionary<string,LoginInfo> ReadLoginInfo(){
   return new JavaScriptSerializer().Deserialize<Dictionary<string,LoginInfo>>(Registry("check-login","--display-names"));
  }
  string authStamp;
  DateTime checkedAt;
  bool retryLogin;
  readonly Dictionary<string,string> lastNames=new Dictionary<string,string>();
  static string LoginLabel(string value){return value=="重复登录"?"共用额度":value;}
  string AuthStamp(){
   var stamp=new StringBuilder();
   foreach(var profile in profiles){
    if(IsWorkBuddy(profile.id)||removed.Contains(profile.id))continue;
    stamp.Append(profile.id).Append(':');
    try{
     var file=new FileInfo(Path.Combine(profile.home,"auth.json"));
     if(file.Exists)stamp.Append(file.LastWriteTimeUtc.Ticks).Append('/').Append(file.Length);
    }catch(IOException){}catch(UnauthorizedAccessException){}
    stamp.Append('|');
   }
   return stamp.ToString();
  }
  void CheckIdentity(bool activated){
   if(initialLoading||!Visible||busy||checkingLogin||!Enabled)return;
   if(retryLogin||AuthStamp()!=authStamp||(activated&&(DateTime.UtcNow-checkedAt).TotalSeconds>60))RefreshLogin();
  }
  void RefreshLogin(){
   if(busy||checkingLogin){retryLogin=true;return;}
   retryLogin=false;authStamp=AuthStamp();checkedAt=DateTime.UtcNow;
   checkingLogin=true;PushState();
   ThreadPool.QueueUserWorkItem(delegate{
    Dictionary<string,LoginInfo> statuses=null;
    try{statuses=ReadLoginInfo();}catch(Exception){}
    PostUI(delegate{
     checkingLogin=false;
     if(busy||authStamp!=AuthStamp()){retryLogin=true;PushState();return;}
     if(statuses==null){loginStatus.Clear();Render();footer.Text="暂无法核验登录，请刷新重试。";return;}
     foreach(var item in statuses)
      if(!String.IsNullOrWhiteSpace(item.Value.nickname))lastNames[item.Key]=item.Value.nickname;
     loginStatus=statuses;Render();NotifyAccountNamesChanged();
    });
   });
  }
  void RefreshProfiles(bool reload=true){if(busy||refreshing||(grid.ContextMenuStrip!=null&&grid.ContextMenuStrip.Visible))return;refreshing=true;
   var cached=new List<Profile>();
   if(!reload)foreach(Profile old in profiles)if(!IsWorkBuddy(old.id))
    cached.Add(new Profile{id=old.id,name=old.name,home=old.home,app=old.app,electronData=old.electronData,loginConfigured=old.loginConfigured});
   ThreadPool.QueueUserWorkItem(delegate{
    try{
     List<Profile> rows=cached;
     if(rows.Count==0){
     string accountList;
     try{accountList=Registry("list","");}
     catch(Exception){
      Run(WindowsPowerShell(),"-NoProfile -File "+Q(Path.Combine(root,"scripts","Repair-CodexInstallation.ps1"))+" -Config "+Q(config),true);
      accountList=Registry("list","");
     }
     rows=new JavaScriptSerializer().Deserialize<List<Profile>>(accountList);}
     FindProcesses(rows);AddWorkBuddyRows(rows);
     PostUI(delegate{bool firstLoad=profiles.Count==0;refreshing=false;
      if(!reload&&profiles.Count==rows.Count&&rows.TrueForAll(r=>profiles.Exists(o=>o.id==r.id&&o.State==r.State&&o.Window==r.Window&&o.Pid==r.Pid&&o.Started==r.Started&&o.name==r.name&&o.WorkBuddyStatus==r.WorkBuddyStatus)))return;
      profiles=rows;GroupCodex(rows);TrackApps();FinishInitialLoad();Render();NotifyAccountNamesChanged();if(firstLoad)RefreshLogin();});}
    catch(Exception e){PostUI(delegate{refreshing=false;FinishInitialLoad();footer.Text="读取账号列表失败："+e.Message;});}
   });}
  void FindProcesses(List<Profile> rows){
   var connections=ReadSyncConnections();
   List<KeyValuePair<int,string>> processes=new List<KeyValuePair<int,string>>();
   var parents=new Dictionary<int,int>();
   var adapters=new HashSet<int>();
   using(var query=new ManagementObjectSearcher("SELECT Name,ProcessId,ParentProcessId,CommandLine FROM Win32_Process WHERE Name='ChatGPT.exe' OR Name LIKE 'codex-deskmate-%.exe'")){
    using(var result=query.Get())foreach(ManagementObject item in result){
     int pid=Convert.ToInt32(item["ProcessId"]);
     string cmd=Convert.ToString(item["CommandLine"]);
     parents[pid]=Convert.ToInt32(item["ParentProcessId"]);
     if(String.Equals(Convert.ToString(item["Name"]),"ChatGPT.exe",StringComparison.OrdinalIgnoreCase)){
      if(cmd.IndexOf("--type=",StringComparison.OrdinalIgnoreCase)<0)processes.Add(new KeyValuePair<int,string>(pid,cmd));
     }else if(cmd.IndexOf("app-server",StringComparison.OrdinalIgnoreCase)>=0)adapters.Add(pid);
    }
   }
   var linked=new HashSet<int>();
   foreach(int adapter in adapters){
    int current=adapter;
    for(int i=0;i<8&&parents.TryGetValue(current,out current);i++)linked.Add(current);
   }
   foreach(Profile row in rows){row.State="未打开";
    foreach(KeyValuePair<int,string> item in processes){if(String.IsNullOrEmpty(row.electronData)||!Native.DataDirectoryMatches(item.Value,row.electronData))continue;
     row.Pid=item.Key;row.Started=Native.StartedAt(row.Pid);row.Window=Native.VisibleWindow(row.Pid);
     row.SyncConnected=connections.Contains(row.id)||linked.Contains(row.Pid);
     bool receiving=File.Exists(Path.Combine(Path.GetDirectoryName(config),"receive-B-in-A.flag"));
     row.State=row.SyncConnected?(receiving?(row.id=="A"?"单向接收 B":"旧同步 · 待重开"):"自动同步"):row.Window==IntPtr.Zero?"后台运行":"独立窗口";break;}
    if(row.Pid==0 && row.id=="A" && String.Equals(Path.GetFullPath(row.home).TrimEnd('\\'),Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),".codex"),StringComparison.OrdinalIgnoreCase)){
     foreach(KeyValuePair<int,string> item in processes){if(item.Value.IndexOf("--user-data-dir",StringComparison.OrdinalIgnoreCase)>=0)continue;IntPtr h=Native.VisibleWindow(item.Key);if(h!=IntPtr.Zero){row.Pid=item.Key;row.Started=Native.StartedAt(row.Pid);row.Window=h;row.Unmanaged=true;row.State="普通窗口 · 未接入同步";break;}}
    }
   }
  }
  HashSet<string> ReadSyncConnections(){
   try{
    var reader=new JavaScriptSerializer();
    var settings=reader.Deserialize<Dictionary<string,object>>(File.ReadAllText(config));
    string file=Path.Combine(Convert.ToString(settings["stateDir"]),"runtime.json");
    if(File.Exists(file)){
     var runtime=reader.Deserialize<SyncRuntime>(File.ReadAllText(file));
     using(Process broker=Process.GetProcessById(runtime.pid)){
      if(!broker.HasExited&&broker.ProcessName.StartsWith("python",StringComparison.OrdinalIgnoreCase)&&runtime.connectedProfiles!=null)
       return new HashSet<string>(runtime.connectedProfiles,StringComparer.Ordinal);
     }
    }
   }catch(IOException){}catch(UnauthorizedAccessException){}catch(ArgumentException){}catch(InvalidOperationException){}
   return new HashSet<string>(StringComparer.Ordinal);
  }
  static string WindowsPowerShell(){return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),"WindowsPowerShell","v1.0","powershell.exe");}
  static bool IsWorkBuddy(string id){return id=="workbuddy-1"||id=="workbuddy-2";}
  void LaunchWorkBuddyAsUser(){
   string user=AskName("输入另一个已有的 Windows 用户",@".\WorkBuddy2");
   if(String.IsNullOrWhiteSpace(user))return;
   string shell=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),"WindowsPowerShell","v1.0","powershell.exe");
   var info=new ProcessStartInfo(shell,"-NoProfile -File "+Q(Path.Combine(root,"scripts","Start-WorkBuddy.ps1"))+" -WindowsUser "+Q(user.Trim()));
   info.UseShellExecute=true;
   try{using(Process launched=Process.Start(info)){}}
   catch(Exception error){MessageBox.Show(this,error.Message,"无法打开 Windows 登录窗口",MessageBoxButtons.OK,MessageBoxIcon.Information);}
  }
  string ReadIsolatedWorkBuddyProfile(){
   string path=Path.Combine(Path.GetDirectoryName(config),"workbuddy-profile-2.txt");
   if(!File.Exists(path))path=Path.Combine(Path.GetDirectoryName(config),"workbuddy-profile-93.txt");
   return File.Exists(path)?File.ReadAllText(path).Trim():null;
  }
  T Library<T>(string action,params string[] args){
   string command="-X utf8 -m deskmate.task_library --config "+Q(config)+" "+action;
   foreach(string arg in args)command+=" "+Q(arg);
   var serializer=new JavaScriptSerializer{MaxJsonLength=64*1024*1024};
   return serializer.Deserialize<T>(Run(python,command,true));
  }
  void NotifyAccountNamesChanged(){if(AccountNamesChanged!=null)AccountNamesChanged();}
  string TaskSourceLabel(LibrarySource source){
   if(source.id.StartsWith("codex:",StringComparison.Ordinal)){
    LoginInfo login;
    if(loginStatus.TryGetValue(source.account,out login)){
     if(!String.IsNullOrWhiteSpace(login.nickname))return login.nickname;
     if(!String.IsNullOrWhiteSpace(login.email))return login.email;
    }
    return "待识别账号";
   }
   if(source.id.StartsWith("workbuddy:",StringComparison.Ordinal)){
    Profile account=profiles.Find(profile=>profile.id=="workbuddy-"+source.account);
    if(account!=null&&account.WorkBuddyIdentity!=null)return account.name;
    return "WorkBuddy";
   }
   return source.platform+(source.readable?"":" · 文件导入");
  }
  void ShowTaskLibrary(){
   using(Form dialog=new Form()){
    dialog.Text="共享任务";dialog.StartPosition=FormStartPosition.CenterParent;dialog.ClientSize=new Size(1060,600);
    dialog.MinimumSize=new Size(960,545);dialog.Font=Font;
    dialog.Controls.Add(LabelAt("共享任务",24,19,350,42,22,true));
    var note=LabelAt("选择来源和聊天，预览接续资料。按住 Ctrl 或 Shift 可以多选。",25,64,740,25,10,false);
    note.Tag="muted";dialog.Controls.Add(note);
    var source=new SourcePicker{DropDownStyle=ComboBoxStyle.DropDownList,AccessibleName="聊天来源",Bounds=new Rectangle(24,101,398,30)};
    dialog.Controls.Add(source);
    var filter=new TextBox{AccessibleName="搜索聊天",Bounds=new Rectangle(24,144,398,29)};
    dialog.Controls.Add(filter);Native.SendMessage(filter.Handle,0x1501,IntPtr.Zero,"搜索聊天");
    var list=new ListBox{AccessibleName="聊天列表",Bounds=new Rectangle(24,185,398,340),IntegralHeight=false,
     DrawMode=DrawMode.OwnerDrawFixed,ItemHeight=51,SelectionMode=SelectionMode.MultiExtended,
     Anchor=AnchorStyles.Top|AnchorStyles.Bottom|AnchorStyles.Left};
    list.DrawItem+=delegate(object sender,DrawItemEventArgs e){
     if(e.Index<0)return;
     bool chosen=(e.State&DrawItemState.Selected)!=0;
     using(var brush=new SolidBrush(chosen?selection:paper))e.Graphics.FillRectangle(brush,e.Bounds);
     using(var line=new Pen(border))e.Graphics.DrawLine(line,e.Bounds.Left+11,e.Bounds.Bottom-1,e.Bounds.Right-11,e.Bounds.Bottom-1);
     Rectangle text=Rectangle.Inflate(e.Bounds,-11,-5);
     TextRenderer.DrawText(e.Graphics,Convert.ToString(list.Items[e.Index]),list.Font,text,ink,TextFormatFlags.WordBreak|TextFormatFlags.EndEllipsis|TextFormatFlags.NoPrefix);
     if((e.State&DrawItemState.Focus)!=0)ControlPaint.DrawFocusRectangle(e.Graphics,text);
    };
    int pointed=-1;
    list.MouseMove+=delegate(object sender,MouseEventArgs e){
     int index=list.IndexFromPoint(e.Location);
     if(index==pointed)return;
     pointed=index;tooltips.SetToolTip(list,index<0?"":Convert.ToString(list.Items[index]));
    };
    list.MouseLeave+=delegate{pointed=-1;tooltips.SetToolTip(list,"");};
    dialog.Controls.Add(list);
    var preview=new TextBox{AccessibleName="接续资料预览",Bounds=new Rectangle(446,101,590,424),Multiline=true,ReadOnly=true,
     ScrollBars=ScrollBars.Vertical,Anchor=AnchorStyles.Top|AnchorStyles.Bottom|AnchorStyles.Left|AnchorStyles.Right};
    dialog.Controls.Add(preview);
    Button import=ButtonAt("导入任务",24,548,112,36,false);
    Button export=ButtonAt("导出 Markdown",882,548,154,36,true);
    import.Anchor=AnchorStyles.Bottom|AnchorStyles.Left;export.Anchor=AnchorStyles.Bottom|AnchorStyles.Right;
    dialog.Controls.Add(import);dialog.Controls.Add(export);export.Enabled=false;
    var status=LabelAt("",150,546,700,38,9,false);status.Tag="muted";status.Anchor=AnchorStyles.Bottom|AnchorStyles.Left|AnchorStyles.Right;dialog.Controls.Add(status);
    ApplyTheme(dialog);
    List<LibraryTask> tasks=new List<LibraryTask>();
    int version=0;
    bool refreshingLabels=false;
    Action updateLabels=delegate{
     bool changed=false;
     foreach(LibrarySource item in source.Items){
      string label=TaskSourceLabel(item);
      if(item.Label!=label){item.Label=label;changed=true;}
     }
     if(!changed)return;
     int index=source.SelectedIndex;
     refreshingLabels=true;
     try{source.RefreshLabels();source.SelectedIndex=index;}
     finally{refreshingLabels=false;}
    };
    AccountNamesChanged+=updateLabels;
    dialog.FormClosed+=delegate{AccountNamesChanged-=updateLabels;};
    Action populate=delegate{
     list.BeginUpdate();
     try{
      list.Items.Clear();
      foreach(LibraryTask task in tasks)if(task.title.IndexOf(filter.Text.Trim(),StringComparison.OrdinalIgnoreCase)>=0)list.Items.Add(task);
     }finally{list.EndUpdate();}
    };
    filter.TextChanged+=delegate{populate();};
    EventHandler loadTasks=async delegate{
     if(refreshingLabels)return;
     var item=source.SelectedItem as LibrarySource;
     tasks.Clear();populate();export.Enabled=false;preview.Clear();
     int request=++version;
     if(item==null)return;
     if(!item.readable){status.Text="请从 "+item.platform+" 保存聊天文本，再点「导入任务」。";return;}
     status.Text="正在读取聊天列表…";
     try{
      var result=await Task.Run(()=>Library<List<LibraryTask>>("list",item.id));
      if(dialog.IsDisposed||request!=version)return;
      tasks=result;populate();status.Text=tasks.Count==0?"这个来源暂无可读取的聊天。":tasks.Count+" 条聊天";
     }catch(Exception error){if(!dialog.IsDisposed&&request==version)status.Text=error.Message.Trim();}
    };
    source.SelectedIndexChanged+=loadTasks;
    list.SelectedIndexChanged+=async delegate{
     var item=source.SelectedItem as LibrarySource;
     var chosen=new List<LibraryTask>();
     foreach(LibraryTask task in list.SelectedItems)chosen.Add(task);
     int request=++version;
     export.Enabled=false;preview.Clear();
     if(item==null||chosen.Count==0)return;
     if(chosen.Count>12){status.Text="一次最多导出 12 条聊天。";return;}
     status.Text="正在读取 "+chosen.Count+" 条聊天…";
     try{
      string content=await Task.Run(()=>{
       var parts=new List<string>();int length=0;
       foreach(LibraryTask task in chosen){
        string part=Library<string>("preview",item.id,task.id);length+=part.Length;
        if(length>8*1024*1024)throw new InvalidOperationException("选中的接续资料太长，请减少选择后重试。");
        parts.Add(part);
       }
       return String.Join("\n\n---\n\n",parts);
      });
      if(dialog.IsDisposed||request!=version)return;
      preview.Text=content.Replace("\r\n","\n").Replace("\n",Environment.NewLine);
      export.Enabled=true;status.Text=chosen.Count==1?"已准备导出":"已准备导出 "+chosen.Count+" 条聊天";
     }catch(Exception error){if(!dialog.IsDisposed&&request==version)status.Text=error.Message.Trim();}
    };
    dialog.Shown+=async delegate{
     status.Text="正在检测聊天来源…";
     try{
      var sources=await Task.Run(()=>Library<List<LibrarySource>>("sources"));
      if(dialog.IsDisposed)return;
      foreach(LibrarySource item in sources){item.Label=TaskSourceLabel(item);source.Items.Add(item);}
      if(source.Items.Count>0)source.SelectedIndex=0;
     }catch(Exception error){if(!dialog.IsDisposed)status.Text=error.Message.Trim();}
    };
    import.Click+=async delegate{
     using(var picker=new OpenFileDialog{Title="导入接续资料",Filter="聊天资料 (*.md;*.txt;*.json)|*.md;*.txt;*.json",CheckFileExists=true}){
      if(picker.ShowDialog(dialog)!=DialogResult.OK)return;
      import.Enabled=false;
      string path=picker.FileName;status.Text="正在导入…";
      try{
       await Task.Run(()=>Library<string>("import",path));
       if(dialog.IsDisposed)return;
       filter.Clear();
       for(int index=0;index<source.Items.Count;index++)if(((LibrarySource)source.Items[index]).id=="imported"){
        if(source.SelectedIndex==index)loadTasks(source,EventArgs.Empty);else source.SelectedIndex=index;
        break;
       }
      }catch(Exception error){if(!dialog.IsDisposed)status.Text=error.Message.Trim();}
      finally{if(!dialog.IsDisposed)import.Enabled=true;}
     }
    };
    export.Click+=delegate{
     string content=preview.Text;
     using(var save=new SaveFileDialog{Title="导出接续资料",Filter="Markdown 文件|*.md",FileName="聊天接续资料.md",OverwritePrompt=false}){
      if(save.ShowDialog(dialog)!=DialogResult.OK)return;
      try{
       using(var stream=new FileStream(save.FileName,FileMode.CreateNew,FileAccess.Write))
       using(var writer=new StreamWriter(stream,new UTF8Encoding(false)))writer.Write(content);
       status.Text="已导出。可将文件附到下一条聊天。";
      }catch(IOException error){status.Text=error.Message;}
      catch(UnauthorizedAccessException error){status.Text=error.Message;}
     }
    };
    dialog.ShowDialog(this);
   }
  }
  void AddWorkBuddyRows(List<Profile> rows){
   if(!File.Exists(Path.Combine(root,"scripts","Start-WorkBuddy.ps1")))return;
   var roots=new Dictionary<int,string>();
   using(var query=new ManagementObjectSearcher("SELECT ProcessId,ParentProcessId,CommandLine FROM Win32_Process WHERE Name='WorkBuddy-app.exe' OR Name='WorkBuddy.exe'")){
    using(var results=query.Get()){
     var candidates=new HashSet<int>();
     var children=new List<KeyValuePair<int,string>>();
     foreach(ManagementObject item in results){
      string cmd=Convert.ToString(item["CommandLine"]);
      if(cmd.Contains("--type="))children.Add(new KeyValuePair<int,string>(Convert.ToInt32(item["ParentProcessId"]),cmd));
      else if(!cmd.Contains("daemon-app-server"))candidates.Add(Convert.ToInt32(item["ProcessId"]));
     }
     foreach(var child in children)if(candidates.Contains(child.Key)&&child.Value.Contains("--user-data-dir")&&!roots.ContainsKey(child.Key))roots[child.Key]=child.Value;
    }
   }
   {
    string isolated=ReadIsolatedWorkBuddyProfile();
    for(int i=1;i<=2;i++){
     if(i==2&&(String.IsNullOrWhiteSpace(isolated)||!Directory.Exists(isolated)))continue;
     string title=i==1?"默认空间":"独立空间";
     string home=i==1?Environment.GetFolderPath(Environment.SpecialFolder.UserProfile):isolated;
     Profile row=new Profile{id="workbuddy-"+i,name=title,State="未打开",home=Path.Combine(home,".workbuddy"),WorkBuddyStatus="待登录"};
     try{
      string snapshot=Path.Combine(row.home,"storage","skeleton","account-snapshot.json");
      if(File.Exists(snapshot)){
       var data=json.Deserialize<Dictionary<string,Dictionary<string,object>>>(File.ReadAllText(snapshot));
       Dictionary<string,object> account;
       object name,uid;
       if(data!=null&&data.TryGetValue("primary",out account)&&account!=null&&account.TryGetValue("uid",out uid)){
        row.WorkBuddyIdentity=Convert.ToString(uid);
        if(account.TryGetValue("nickname",out name)&&!String.IsNullOrWhiteSpace(Convert.ToString(name)))row.name=Convert.ToString(name);
        row.WorkBuddyStatus="本地账号已识别";
       }
      }
     }catch(IOException){}catch(ArgumentException){}catch(UnauthorizedAccessException){}catch(InvalidOperationException){}
     foreach(var proc in roots){
      if(!Native.DataDirectoryMatches(proc.Value,Path.Combine(row.home,"app")))continue;
      row.Pid=proc.Key;row.Started=Native.StartedAt(row.Pid);row.Window=Native.VisibleWindow(row.Pid);
      row.State=row.Window==IntPtr.Zero?"后台运行":"已打开";break;
     }
     Profile duplicate=rows.Find(other=>IsWorkBuddy(other.id)&&!String.IsNullOrEmpty(row.WorkBuddyIdentity)&&other.WorkBuddyIdentity==row.WorkBuddyIdentity);
     if(duplicate!=null)duplicate.WorkBuddyStatus=row.WorkBuddyStatus="同一账号";
     rows.Add(row);
    }
   }
  }
  void Render(){rendering=true;string filter=search.Text.Trim();int index=0;foreach(Profile p in profiles){
    if(removed.Contains(p.id))continue;
    LoginInfo verified;
    loginStatus.TryGetValue(p.id,out verified);
    string login=verified!=null?verified.status:p.loginConfigured?"待核验":"未核验";
    bool workbuddy=IsWorkBuddy(p.id);
    string display=(workbuddy?(p.id=="workbuddy-1"?"01":"02"):p.id)+"   /   "+DisplayAccount(p,verified);
    string platform=workbuddy?"WorkBuddy":"Codex";
    if(filter.Length>0&&(display+" "+platform+" "+p.id).IndexOf(filter,StringComparison.OrdinalIgnoreCase)<0)continue;
    if(index==grid.Rows.Count)grid.Rows.Add();
    DataGridViewRow row=grid.Rows[index++];row.Tag=p;
    row.SetValues(selected.Contains(p.id),platform,display,p.State,workbuddy?p.WorkBuddyStatus:LoginLabel(login),!workbuddy||p.Window!=IntPtr.Zero?"显示窗口":p.Pid!=0?"后台运行":"启动窗口","删除");
    row.Cells[2].ToolTipText=display;
    row.Cells[1].Style.ForeColor=accent;row.Cells[3].Style.ForeColor=p.Window!=IntPtr.Zero?accent:muted;row.Cells[4].Style.ForeColor=login=="重复登录"||p.WorkBuddyStatus=="同一账号"?(dark?Color.LightSalmon:Color.Firebrick):muted;
    row.Cells[5].ToolTipText=Convert.ToString(row.Cells[5].Value);row.Cells[6].ToolTipText="从管理器移除";
   }while(grid.Rows.Count>index)grid.Rows.RemoveAt(grid.Rows.Count-1);rendering=false;
   grid.Visible=view=="list";cards.Visible=view!="list";
   listView.BackColor=view=="list"?selection:control;
   cardView.BackColor=view=="cards"?selection:control;
   stackView.BackColor=view=="stack"?selection:control;
   if(view!="list")RenderCards();
   UpdateFooter();
  }
  static string DisplayAccount(Profile profile,LoginInfo login){
   if(IsWorkBuddy(profile.id)||login==null)return profile.name;
   string email=login.email,nickname=login.nickname;
   if(String.IsNullOrWhiteSpace(email))return String.IsNullOrWhiteSpace(nickname)?profile.name:nickname;
   return String.IsNullOrWhiteSpace(nickname)||String.Equals(email,nickname,StringComparison.OrdinalIgnoreCase)?
    email:email+"（"+nickname+"）";
  }
  void RenderCards(){
   string key=view+":"+cards.ClientSize.Width+":"+dark;
   foreach(DataGridViewRow row in grid.Rows){
    var p=(Profile)row.Tag;
    if(p!=null)key+="|"+p.id+":"+p.State+":"+row.Cells[2].Value+":"+row.Cells[4].Value+":"+selected.Contains(p.id);
   }
   if(cardKey==key)return;
   cardKey=key;cards.SuspendLayout();
   try{
    while(cards.Controls.Count>0)cards.Controls[0].Dispose();
    int available=Math.Max(360,cards.ClientSize.Width-28);
    foreach(DataGridViewRow row in grid.Rows){
     var p=(Profile)row.Tag;if(p==null)continue;
     string name=Convert.ToString(row.Cells[2].Value);
     bool stacked=view=="stack";
     int width=stacked?available-24:available/2;
     Panel panel=new Panel{Width=width,Height=stacked?84:125,Margin=new Padding(stacked?12:4,4,4,7),Tag="paper",BorderStyle=BorderStyle.FixedSingle};
     CheckBox check=new CheckBox{Bounds=new Rectangle(13,16,22,24),Checked=selected.Contains(p.id),AccessibleName="选择 "+name};
     check.CheckedChanged+=delegate{if(check.Checked)selected.Add(p.id);else selected.Remove(p.id);UpdateFooter();};
     panel.Controls.Add(check);
     panel.Controls.Add(LabelAt(name,42,14,width-228,25,11,true));
     Label details=LabelAt(row.Cells[1].Value+"  ·  "+row.Cells[4].Value,42,44,width-228,25,9,false);
     details.Tag="muted";panel.Controls.Add(details);
     int top=stacked?21:76;
     Button open=ButtonAt(Convert.ToString(row.Cells[5].Value),width-165,top,94,34,false);
     open.Click+=delegate{Launch(new List<string>{p.id});};panel.Controls.Add(open);
     Button remove=ButtonAt("删除",width-62,top,51,34,false);
     remove.Click+=delegate{if(!busy)RemoveAccount(p,name);};panel.Controls.Add(remove);
     ApplyTheme(panel);cards.Controls.Add(panel);
    }
   }finally{cards.ResumeLayout();}
  }
  void UpdateFooter(){
   int count=0,opened=0,unmanaged=0;
   foreach(Profile p in profiles){
    if(removed.Contains(p.id))continue;
    count++;if(p.Window!=IntPtr.Zero)opened++;if(p.Unmanaged)unmanaged++;
   }
   footer.Text=count+" 个账号   ·   "+opened+" 个窗口已打开   ·   "+profiles.FindAll(p=>p.Pid!=0&&p.Window==IntPtr.Zero).Count+" 个后台实例";
   if(unmanaged>0)footer.Text+="   ·   普通窗口 "+unmanaged;
   batch.Text=selected.Count==0?"启动所选":"启动所选（"+selected.Count+"）";batch.Enabled=!busy&&selected.Count>0;
   restore.Visible=removed.Count>0;PushState();
  }
  void SaveRemovedAccounts(HashSet<string> next){
   string temporary=removedPath+"."+Guid.NewGuid().ToString("N")+".tmp";
   try{
    File.WriteAllText(temporary,json.Serialize(next),Encoding.UTF8);
    if(File.Exists(removedPath))File.Replace(temporary,removedPath,null);
    else File.Move(temporary,removedPath);
    removed=next;
    selected.RemoveWhere(removed.Contains);
    Render();
   }catch(IOException error){
    MessageBox.Show(this,error.Message,"无法保存账号列表",MessageBoxButtons.OK,MessageBoxIcon.Error);
   }catch(UnauthorizedAccessException error){
    MessageBox.Show(this,error.Message,"无法保存账号列表",MessageBoxButtons.OK,MessageBoxIcon.Error);
   }finally{if(File.Exists(temporary))File.Delete(temporary);}
  }
  void RemoveAccount(Profile profile,string display){
   if(MessageBox.Show(this,"从管理器移除「"+display+"」？\n\n登录、聊天和已打开的窗口会保留。你可以在左侧「已移除账号」恢复。","删除账号入口",MessageBoxButtons.OKCancel,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.OK)return;
   var next=new HashSet<string>(removed);next.Add(profile.id);SaveRemovedAccounts(next);
  }
  void ShowRemovedAccounts(){
   if(restoreMenu.Visible)return;
   restoreMenu.Items.Clear();
   foreach(Profile profile in profiles){
    if(!removed.Contains(profile.id))continue;
    LoginInfo login;loginStatus.TryGetValue(profile.id,out login);
    string name=DisplayAccount(profile,login);
    string id=profile.id;
    restoreMenu.Items.Add("恢复 "+name,null,delegate{
     var next=new HashSet<string>(removed);next.Remove(id);SaveRemovedAccounts(next);
    });
   }
   if(restoreMenu.Items.Count>0)restoreMenu.Show(restore,new Point(0,restore.Height));
  }
  void Work(Action action,Action afterSuccess=null){if(busy)return;busy=true;add.Enabled=refresh.Enabled=grid.Enabled=false;batch.Enabled=false;
   footer.Padding=new Padding(33,0,0,0);footer.Text="正在处理…";loadingTimer.Start();
   ThreadPool.QueueUserWorkItem(delegate{
    Exception failure=null;try{action();}catch(Exception e){failure=e;}PostUI(delegate{
     busy=false;StopAnimationIfIdle();footer.Padding=Padding.Empty;add.Enabled=refresh.Enabled=grid.Enabled=true;
     if(failure!=null)MessageBox.Show(this,failure.Message,"操作未完成",MessageBoxButtons.OK,MessageBoxIcon.Information);
     UpdateFooter();
     if(failure==null&&afterSuccess!=null)afterSuccess();
     if(!IsDisposed)RefreshProfiles();
    });});
  }
  readonly Dictionary<string,DateTime> launches=new Dictionary<string,DateTime>();
  readonly Dictionary<string,long> owned=new Dictionary<string,long>();
  bool exitApproved;
  void GroupCodex(List<Profile> rows){
   Profile first=rows.Find(r=>r.id=="A"&&r.Window!=IntPtr.Zero);
   if(first==null)return;
   try{
    uint pid;
    if(Native.GetWindowThreadProcessId(first.Window,out pid)==0||pid!=first.Pid)return;
    string id=TaskbarGroup.WindowId(first.Window,null)??TaskbarGroup.ProcessId(first.Pid);
    if(String.IsNullOrEmpty(id))id="com.openai.codex";
    foreach(var r in rows){
     if(r==first||r.Window==IntPtr.Zero||IsWorkBuddy(r.id)||!String.Equals(first.app,r.app,StringComparison.OrdinalIgnoreCase))continue;
     if(Native.GetWindowThreadProcessId(r.Window,out pid)!=0&&pid==r.Pid)
      TaskbarGroup.WindowId(r.Window,id);
    }
   }catch(COMException){}catch(ArgumentException){}catch(InvalidOperationException){}catch(System.ComponentModel.Win32Exception){}
  }
  void TrackApps(){
   foreach(var profile in profiles){
    DateTime since;
    if(!launches.TryGetValue(profile.id,out since))continue;
    if(DateTime.UtcNow-since>TimeSpan.FromSeconds(60)){launches.Remove(profile.id);continue;}
    if(profile.Pid==0||profile.Unmanaged)continue;
    try{using(var proc=Process.GetProcessById(profile.Pid)){
     if(proc.StartTime.ToUniversalTime()>=since)owned[profile.id]=proc.StartTime.ToUniversalTime().Ticks;
    }}catch(Exception){}
    launches.Remove(profile.id);
   }
  }
  bool IsSessionApp(Profile p){
   long ticks;
   if(p.Unmanaged||p.Pid==0||!owned.TryGetValue(p.id,out ticks))return false;
   try{using(var proc=Process.GetProcessById(p.Pid))return proc.StartTime.ToUniversalTime().Ticks==ticks;}
   catch(Exception){return false;}
  }
  static Dictionary<int,int> ProcessTree(){
   var parents=new Dictionary<int,int>();
   using(var query=new ManagementObjectSearcher("SELECT ProcessId,ParentProcessId FROM Win32_Process"))
   using(var results=query.Get())foreach(ManagementObject item in results)parents[Convert.ToInt32(item["ProcessId"])]=Convert.ToInt32(item["ParentProcessId"]);
   return parents;
  }
  static Dictionary<int,long> Family(Dictionary<int,int> parents,int rootPid){
   var family=new Dictionary<int,long>();
   foreach(int pid in parents.Keys){
    int ancestor=pid;
    for(int depth=0;depth<32&&ancestor>0;depth++){
     if(ancestor==rootPid){
      try{using(var process=Process.GetProcessById(pid))family[pid]=process.StartTime.ToUniversalTime().Ticks;}catch(Exception){}
      break;
     }
     if(!parents.TryGetValue(ancestor,out ancestor))break;
    }
   }
   return family;
  }
  static bool SameProcess(int pid,long started){
   try{using(var proc=Process.GetProcessById(pid))return proc.StartTime.ToUniversalTime().Ticks==started;}catch(Exception){return false;}
  }
  void ShowProcesses(Action<string> present=null){
   if(busy)return;
   var summary=new StringBuilder();
   Work(delegate{
    var rows=new JavaScriptSerializer().Deserialize<List<Profile>>(Registry("list",""));FindProcesses(rows);AddWorkBuddyRows(rows);
    var parents=ProcessTree();
    foreach(var row in rows)if(row.Pid>0){
     var family=Family(parents,row.Pid);
     long bytes=0;
     foreach(var entry in family)try{using(var proc=Process.GetProcessById(entry.Key))bytes+=proc.WorkingSet64;}catch(Exception){}
     summary.AppendLine(row.id+"   /   "+row.State+"   /   PID "+row.Pid+"   /   "+family.Count+" 个进程   /   约 "+(bytes/1048576)+" MB");
    }
   },delegate{string report=(summary.Length==0?"未检测到已配置的实例。":summary.ToString())+"\n每行是一个实例，内存为进程树工作集之和，可能重复计算共享页。\n普通 Codex 窗口不会被关闭。\n勾选托管的 Codex 可请求退出整个实例。WorkBuddy 关窗后会检查托盘驻留，仍运行时会另行询问。";if(present!=null)present(report);else MessageBox.Show(this,report,"后台实例");});
  }
  static bool MatchesManagedCodex(Profile p,Process proc,long started){
   if(p.Unmanaged||String.IsNullOrEmpty(p.electronData)||p.Pid!=proc.Id||proc.HasExited||
      proc.StartTime.ToUniversalTime().Ticks!=started||proc.ProcessName!="ChatGPT")return false;
   using(var query=new ManagementObjectSearcher("SELECT ExecutablePath,CommandLine FROM Win32_Process WHERE ProcessId="+proc.Id))
   using(var results=query.Get())foreach(ManagementObject item in results){
    string cmd=Convert.ToString(item["CommandLine"]);
    return String.Equals(Convert.ToString(item["ExecutablePath"]),p.app,StringComparison.OrdinalIgnoreCase)
     &&cmd.IndexOf("--type=",StringComparison.OrdinalIgnoreCase)<0&&Native.DataDirectoryMatches(cmd,p.electronData);
   }
   return false;
  }
  // WorkBuddy passes the data directory to Electron helpers, not its parent.
  // Require a matching parent, start time, executable and unambiguous children.
  static bool MatchesWorkBuddy(Profile row,Process proc){
   if(!IsWorkBuddy(row.id)||row.Unmanaged||String.IsNullOrEmpty(row.home)||proc.Id!=row.Pid||
      proc.HasExited||row.Started<=0||proc.StartTime.ToUniversalTime().Ticks!=row.Started||
      (proc.ProcessName!="WorkBuddy-app"&&proc.ProcessName!="WorkBuddy"))return false;
   string exe=proc.MainModule.FileName;
   bool parent=false,child=false;
   using(var query=new ManagementObjectSearcher("SELECT ProcessId,ParentProcessId,ExecutablePath,CommandLine FROM Win32_Process WHERE ProcessId="+row.Pid+" OR ParentProcessId="+row.Pid))
   using(var results=query.Get())foreach(ManagementObject item in results){
    if(!String.Equals(Convert.ToString(item["ExecutablePath"]),exe,StringComparison.OrdinalIgnoreCase))continue;
    string cmd=Convert.ToString(item["CommandLine"]);
    if(Convert.ToInt32(item["ProcessId"])==row.Pid){
     parent=cmd.Length>0&&!cmd.Contains("--type=")&&!cmd.Contains("daemon-app-server");
    }else if(cmd.Contains("--type=")&&cmd.Contains("--user-data-dir")){
     if(!Native.DataDirectoryMatches(cmd,Path.Combine(row.home,"app")))return false;
     child=true;
    }
   }
   return parent&&child;
  }
  static bool MatchesInstance(Profile p,Process proc){
   return IsWorkBuddy(p.id)?MatchesWorkBuddy(p,proc):MatchesManagedCodex(p,proc,p.Started);
  }
  readonly Dictionary<string,DateTime> pendingBuddy=new Dictionary<string,DateTime>();
  readonly HashSet<string> slowBuddy=new HashSet<string>();
  readonly System.Windows.Forms.Timer buddyTimer=new System.Windows.Forms.Timer{Interval=1500};
  static bool BuddyInteractive(Profile p){
   if(p.Window==IntPtr.Zero||p.Started<=0)return false;
   try{
    string path=Path.Combine(p.home,"logs","AppStartup.log");
    if(File.GetLastWriteTimeUtc(path).Ticks<p.Started)return false;
    using(var input=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)){
     input.Seek(Math.Max(0,input.Length-8192),SeekOrigin.Begin);
     using(var reader=new StreamReader(input)){
      string line;
      while((line=reader.ReadLine())!=null){
       DateTimeOffset stamp;int sep=line.IndexOf(' ');
       if(sep>0&&line.Contains("[Perf]")&&line.Contains("first_interactive_ms=")&&
          DateTimeOffset.TryParse(line.Substring(0,sep),out stamp)&&stamp.UtcDateTime.Ticks>=p.Started)return true;
      }
     }
    }
   }catch(IOException){}catch(UnauthorizedAccessException){}
   return false;
  }
  void MonitorBuddy(object sender,EventArgs e){
   if(busy||refreshing)return;
   foreach(string id in new List<string>(pendingBuddy.Keys)){
    Profile p=profiles.Find(r=>r.id==id);
    bool ready=p!=null&&BuddyInteractive(p);
    if(!ready&&(DateTime.UtcNow-pendingBuddy[id]).TotalSeconds<45)continue;
    pendingBuddy.Remove(id);
    if(!ready)slowBuddy.Add(id);
    if(p!=null&&p.Pid!=0){
     var h=ClientWindow(p.Pid);
     if(h!=IntPtr.Zero&&SameProcess(p.Pid,p.Started)&&Native.IsWindowVisible(h)){
      Native.ShowWindowAsync(h,3);
     }
    }
   }
   if(pendingBuddy.Count==0)buddyTimer.Stop();
   PushState();RefreshProfiles(false);
  }
  static IntPtr ClientWindow(int pid){
   IntPtr found=IntPtr.Zero;
   Native.EnumWindows(delegate(IntPtr h,IntPtr unused){
    uint owner;Native.GetWindowThreadProcessId(h,out owner);
    if(owner!=pid)return true;
    var cls=new StringBuilder(100);
    Native.GetClassName(h,cls,cls.Capacity);
    if(cls.ToString()!="Chrome_WidgetWin_1")return true;
    found=h;return !Native.IsWindowVisible(h);
   },IntPtr.Zero);
   return found;
  }
  static bool RestoreManaged(Profile p){
   if(p.Unmanaged)return false;
   try{
    using(var proc=Process.GetProcessById(p.Pid)){
     if(!MatchesInstance(p,proc))return false;
     var h=ClientWindow(p.Pid);
     if(h==IntPtr.Zero)return false;
     if(!Native.ShowWindowAsync(h,IsWorkBuddy(p.id)?3:9))return false;
     Native.SetForegroundWindow(h);return true;
    }
   }catch(Exception){return false;}
  }
  void ClosePlainKeepingLogin(Profile p){
   if(p==null||p.id!="A"||!p.Unmanaged||p.Pid<=0||p.Window==IntPtr.Zero||busy)return;
   if(MessageBox.Show(this,"请先保存工作。关闭此普通 Codex 窗口可能中断任务。保留登录信息，不清除聊天，也不强制结束后台进程。","关闭窗口 · 保留登录信息",MessageBoxButtons.OKCancel,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.OK)return;
   try{
    using(var proc=Process.GetProcessById(p.Pid)){
     if(!SameProcess(p.Pid,p.Started)||proc.ProcessName!="ChatGPT"||proc.MainWindowHandle!=p.Window)throw new InvalidOperationException();
     bool matches=false;
     using(var query=new ManagementObjectSearcher("SELECT ExecutablePath,CommandLine FROM Win32_Process WHERE ProcessId="+p.Pid))
     using(var result=query.Get())foreach(ManagementObject item in result){
      string cmd=Convert.ToString(item["CommandLine"]);
      matches=String.Equals(Convert.ToString(item["ExecutablePath"]),p.app,StringComparison.OrdinalIgnoreCase)
       &&!String.IsNullOrEmpty(cmd)&&cmd.IndexOf("--type=",StringComparison.OrdinalIgnoreCase)<0
       &&cmd.IndexOf("--user-data-dir",StringComparison.OrdinalIgnoreCase)<0;
     }
     if(!matches||!proc.CloseMainWindow())throw new InvalidOperationException();
    }
    footer.Text="已请求关窗，登录信息保留";
   }catch(Exception){MessageBox.Show(this,"窗口状态已改变，未关闭。请刷新后再试。","恒星");}
   RefreshProfiles();
  }
  void RequestQuit(Profile p,Process proc){
   if(!MatchesManagedCodex(p,proc,p.Started))return;
   IntPtr h=ClientWindow(p.Pid);
   if(h==IntPtr.Zero)return;
   Native.ShowWindow(h,9);Native.SetForegroundWindow(h);
   Run(WindowsPowerShell(),"-NoProfile -File "+Q(Path.Combine(root,"scripts","Exit-CodexWindow.ps1"))+
       " -Config "+Q(config)+" -ProfileId "+Q(p.id)+" -ProcessId "+p.Pid+" -Started "+p.Started+" -WindowHandle "+h.ToInt64(),true);
  }
  void VerifyQuit(List<Profile> targets,Dictionary<int,long> children,bool exiting,bool restart){
   var force=new List<Profile>();
   foreach(var p in targets)if(SameProcess(p.Pid,p.Started))force.Add(p);
   if(force.Count>0){
    string labels=String.Join("\n",force.ConvertAll(p=>p.id+" · "+p.name+"   PID "+p.Pid).ToArray());
    if(MessageBox.Show(this,"以下实例仍在运行：\n"+labels+
      "\n\n请先检查客户端的保存提示。强制结束可能丢失未保存的内容并中断任务。只结束上述主进程，保留其他账号。是否强制结束？",
      "正常退出未完成",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)==DialogResult.Yes){
     Work(delegate{
      foreach(var p in force){
       if(!SameProcess(p.Pid,p.Started))continue;
       using(var proc=Process.GetProcessById(p.Pid)){
        if(!MatchesInstance(p,proc))throw new InvalidOperationException("进程信息已变化，已取消强制结束。");
        proc.Kill();proc.WaitForExit(3000);
       }
      }
      var settle=Stopwatch.StartNew();
      while(settle.ElapsedMilliseconds<5000){
       bool pending=false;
       foreach(var item in children)if(SameProcess(item.Key,item.Value)){pending=true;break;}
       if(!pending)break;
       Thread.Sleep(250);
      }
     },delegate{ReportExit(targets,children,exiting,restart);});
     return;
    }
   }
   ReportExit(targets,children,exiting,restart);
  }
  void ReportExit(List<Profile> targets,Dictionary<int,long> children,bool exiting,bool restart){
   var alive=new List<string>();
   foreach(var p in targets)if(SameProcess(p.Pid,p.Started))alive.Add(p.id+" · PID "+p.Pid);
   foreach(var entry in children)if(SameProcess(entry.Key,entry.Value))alive.Add("子进程 PID "+entry.Key);
   if(alive.Count>0)MessageBox.Show(this,"以下进程仍在运行，未自动结束：\n"+String.Join("\n",alive.ToArray()),"仍有后台进程");
   else if(exiting){exitApproved=true;Close();}
   else if(restart){
    var previous=targets[0];
    var current=profiles.Find(x=>x.id==previous.id);
    if(current==null||removed.Contains(previous.id)||!IsWorkBuddy(previous.id))return;
    if(current.Pid!=0&&(current.Pid!=previous.Pid||current.Started!=previous.Started)){
     MessageBox.Show(this,"该实例已经重新启动，不再重复打开。","恒星");return;
    }
    current.Pid=0;current.Window=IntPtr.Zero;current.Started=0;
    launches.Remove(current.id);
    Launch(new List<string>{current.id});
   }else footer.Text="所选实例已退出";
  }
  void CloseAccounts(bool exiting,HashSet<string> requested=null,bool restart=false){
   if(busy)return;
   var targets=profiles.FindAll(p=>p.Pid>0&&!p.Unmanaged&&(exiting?IsSessionApp(p):(requested??selected).Contains(p.id)));
   if(targets.Count==0){MessageBox.Show(this,"没有可退出的托管实例。普通 Codex 窗口由你自行关闭。","恒星");return;}
   if(restart&&(targets.Count!=1||!IsWorkBuddy(targets[0].id)||exiting))return;
   if(!exiting&&MessageBox.Show(this,(restart?"将使用原账号目录重启。仅在旧进程退出后重新打开。\n":"")+"请先保存工作。以下实例的所有窗口及任务可能关闭：\n"+
    String.Join("\n",targets.ConvertAll(p=>p.id+" · "+p.name).ToArray())+
    "\n\nCodex 将请求退出客户端，保留登录。WorkBuddy 先请求关窗，再检查后台。若仍驻留，将另行询问是否结束。",restart?"重启 WorkBuddy":"退出所选实例",
    MessageBoxButtons.OKCancel,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.OK)return;
   foreach(var p in targets){pendingBuddy.Remove(p.id);slowBuddy.Remove(p.id);}
   var children=new Dictionary<int,long>();
   Work(delegate{
    var parents=ProcessTree();
    foreach(var p in targets){
     if(!SameProcess(p.Pid,p.Started))continue;
     foreach(var entry in Family(parents,p.Pid))if(entry.Key!=p.Pid)children[entry.Key]=entry.Value;
     try{
      using(var proc=Process.GetProcessById(p.Pid)){
       if(IsWorkBuddy(p.id)){
        if(MatchesWorkBuddy(p,proc)&&proc.MainWindowHandle!=IntPtr.Zero&&proc.MainWindowHandle==ClientWindow(p.Pid))proc.CloseMainWindow();
       }else RequestQuit(p,proc);
      }
     }catch(Exception){/* Verify the original process below even if the menu is unavailable. */}
    }
    var watch=Stopwatch.StartNew();
    while(watch.ElapsedMilliseconds<6500){
     bool alive=targets.Exists(p=>SameProcess(p.Pid,p.Started));
     if(!alive)foreach(var entry in children)if(SameProcess(entry.Key,entry.Value)){alive=true;break;}
     if(!alive)break;
     Thread.Sleep(250);
    }
   },delegate{VerifyQuit(targets,children,exiting,restart);});
  }
  void Launch(List<string> ids,bool loginOnly=false){if(busy)return;List<string> start=new List<string>();foreach(string id in ids){Profile p=profiles.Find(delegate(Profile row){return row.id==id;});if(p==null)continue;
    if(ids.Count==1&&!IsWorkBuddy(id))loginOnly=true;
    if(pendingBuddy.ContainsKey(id)){PushState();continue;}
    if(p.Pid!=0&&!p.Unmanaged){
     if(RestoreManaged(p)){GroupCodex(profiles);slowBuddy.Remove(id);RefreshProfiles(false);continue;}
     MessageBox.Show(this,"没有可恢复的原窗口，已阻止重复启动。请刷新状态或退出后台实例。","恒星");RefreshProfiles();return;
    }
    if(p.Window!=IntPtr.Zero){
     Native.ShowWindow(p.Window,9);Native.SetForegroundWindow(p.Window);
     
    }else if(p.Pid!=0){
     MessageBox.Show(this,"该实例仍在后台，请先从系统托盘恢复或退出。为防止重复启动，本次不再打开。","恒星");return;
    }else start.Add(id);}
   if(start.Count==0)return;
   foreach(string id in start){
    DateTime began;
    if(launches.TryGetValue(id,out began)&&DateTime.UtcNow-began<TimeSpan.FromSeconds(8)){
     footer.Text="窗口正在启动，请稍候…";return;
    }
   }
   foreach(string id in start){launches[id]=DateTime.UtcNow;slowBuddy.Remove(id);}
   Work(delegate{
    string shell=WindowsPowerShell();
    foreach(string id in start.FindAll(IsWorkBuddy)){
     string options=id=="workbuddy-1"?" -NativeDefault":" -Instance 2 -IsolatedProfile "+Q(ReadIsolatedWorkBuddyProfile());
     Run(shell,"-NoProfile -File "+Q(Path.Combine(root,"scripts","Start-WorkBuddy.ps1"))+options,false);
    }
    List<string> codexStart=start.FindAll(id=>!IsWorkBuddy(id));
    if(codexStart.Count>0){
     Run(shell,"-NoProfile -File "+Q(Path.Combine(root,"scripts","Start-Deskmate.ps1"))+" -Config "+Q(config)+" -Python "+Q(python)+" -Profiles "+Q(String.Join(",",codexStart.ToArray()))+" -ProjectHistory"+(loginOnly?" -LoginOnly":""),false);
    }
   },delegate{
    foreach(string id in start.FindAll(IsWorkBuddy))pendingBuddy[id]=DateTime.UtcNow;
    if(pendingBuddy.Count>0){buddyTimer.Start();PushState();}
    var settle=new System.Windows.Forms.Timer{Interval=2800};
    settle.Tick+=delegate{settle.Dispose();if(!IsDisposed)RefreshProfiles(false);};settle.Start();
    if(!start.TrueForAll(IsWorkBuddy)){
     RefreshLogin();
     string marker=Path.Combine(Path.GetDirectoryName(config),"manager-sidebar-warning.txt");
     if(File.Exists(marker)&&new FileInfo(marker).Length>0)
      MessageBox.Show(this,"窗口已启动，但侧栏项目未能全部同步。请检查各配置目录，在恒星设置中重试同步。","恒星");
    }
   });
  }
  string AskName(string title,string initial){using(Form f=new Form()){f.Text=title;f.StartPosition=FormStartPosition.CenterParent;f.ClientSize=new Size(400,164);f.FormBorderStyle=FormBorderStyle.FixedDialog;f.MaximizeBox=f.MinimizeBox=false;f.Font=Font;f.Controls.Add(LabelAt("账号名称",22,18,340,24,10,false));TextBox text=new TextBox();text.Text=initial;text.Bounds=new Rectangle(22,49,354,28);text.AccessibleName="账号名称";f.Controls.Add(text);Button ok=ButtonAt("保存",270,106,106,34,true);ok.DialogResult=DialogResult.OK;f.Controls.Add(ok);Button cancel=ButtonAt("取消",155,106,98,34,false);cancel.DialogResult=DialogResult.Cancel;f.Controls.Add(cancel);f.AcceptButton=ok;f.CancelButton=cancel;return f.ShowDialog(this)==DialogResult.OK?text.Text:null;}}
  void AddAccount(){string name=AskName("添加账号","新账号 "+(profiles.Count+1));if(name==null)return;Work(delegate{Registry("add","--name "+Q(name));});}
  void RenameCurrent(){if(grid.CurrentRow==null||busy)return;Profile p=(Profile)grid.CurrentRow.Tag;if(IsWorkBuddy(p.id))return;string name=AskName("重命名账号",p.name);if(name==null)return;Work(delegate{Registry("rename","--profile "+Q(p.id)+" --name "+Q(name));});}
 }
 public static class ManagerProgram {
  [STAThread] public static int Main(string[] args){if(args.Length!=3)return 2;Native.SetProcessDPIAware();string key;
   using(SHA256 hash=SHA256.Create()){key="Local\\CodexDeskmateManager-"+BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(Path.GetFullPath(args[0]).ToLowerInvariant()))).Replace("-","").Substring(0,20);}
   bool created;using(Mutex mutex=new Mutex(true,key,out created)){if(!created){IntPtr h=Native.FindWindow(null,"恒星 · 账号工作台");if(h!=IntPtr.Zero){Native.ShowWindow(h,9);Native.SetForegroundWindow(h);}return 0;}
    Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);Application.Run(new ManagerForm(args[0],args[1],args[2]));return 0;}
  }
 }
}



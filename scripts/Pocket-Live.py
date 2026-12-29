"""Local A/B reader. Only user and assistant text, never tool/command output."""
import asyncio, sys, queue, time, threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from deskmate.config import Settings
from deskmate import live_layout as monitor
from deskmate.project_history import History,canonical

CFG = Path.home()/'Documents/Codex/Tools/CodexDeskmateCandidate/config.local.json'
events = queue.Queue()
stop = threading.Event()
choice = None

def visible(entries):
    lines = []
    for entry in reversed(entries):
        item = entry.get('item',{})
        if item.get('type') == 'userMessage':
            text = '\n'.join(c.get('text','') for c in item.get('content',[]) if c.get('type')=='text')
            who='我'
        elif item.get('type') == 'agentMessage':
            text = item.get('text','')
            who='Codex'
        else:
            continue
        if text.strip():
            lines.append((who,text.strip()))
    return lines

async def collect(sources):
    found={}
    for h in sources:
        for ident,row in (await h.snapshot()).items():
            if any(canonical(str(ROOT))==p for p in h.local[row['projectId']]):
                found[ident]=(h,row)
    return found

async def recent(h,ident):
    entries=[]
    params=dict(threadId=ident,sortDirection='desc',limit=80,deferImages=True,
                deferOutput=dict(commandExecution=True,mcpToolCall=True))
    for _ in range(6):
        page=await h.read('thread/items/list',params)
        entries.extend(page['data'])
        if not page.get('nextCursor') or len(visible(entries))>=12:
            break
        params['cursor']=page['nextCursor']
    return visible(entries)[-24:]

async def run(check):
    s=Settings.load(CFG)
    sources=[History(s,v,CFG) for v in 'AB']
    homes={k:s.profiles[k]['home'] for k in 'AB'}
    watcher=monitor.Changes(homes)
    stamps={}
    last=None
    data={}
    refresh=True
    try:
        while not stop.is_set():
            try:
                changes=watcher.changed()
                for h in sources:
                    if refresh or any(k==h.source for k,_ in changes):
                        stamp=(monitor.chat_stamp(homes[h.source]),monitor.layout(homes[h.source]),h.enabled())
                        if stamps.get(h.source)!=stamp:
                            stamps[h.source]=stamp
                            h.cache.clear()
                            refresh=True
                if refresh:
                    data=await collect(sources)
                    refresh=False
                ids=sorted(data,key=lambda i:data[i][1].get('updatedAt',0),reverse=True)
                labels={i:'  '+data[i][0].source+'   '+time.strftime('%m-%d %H:%M',time.localtime(data[i][1]['createdAt']))+'   '+(data[i][1].get('name') or '未命名聊天') for i in ids}
                if check:
                    for i in ids:
                        print(data[i][0].source,i,len(await recent(data[i][0],i)))
                    assert ids
                    return
                key=choice if choice in data else next(iter(ids),None)
                events.put(('rows',labels,key))
                if key:
                    h,row=data[key]
                    version=(key,row.get('updatedAt'),row.get('preview'))
                    if version!=last or (h.source,monitor.TURNS) in changes:
                        events.put(('text',key,await recent(h,key)))
                        last=version
                else:
                    last=None
                await watcher.wait()
            except Exception as exc:
                refresh=True
                last=None
                if check:raise
                events.put(('error',type(exc).__name__,None))
                await asyncio.sleep(2)
    finally:
        watcher.close()
        for h in sources:await h.close()

def main():
    global choice
    win=tk.Tk()
    win.title('恒星   /   口袋同桌   ·   A + B')
    if '--check' in sys.argv:
        win.withdraw()
    win.geometry('1100x720')
    win.minsize(820,480)
    win.configure(bg='#f5f7fa')
    font='Microsoft YaHei UI'
    tk.Label(win,text='口袋同桌    /    共享聊天',font=(font,17,'bold'),bg='#f5f7fa',fg='#142738').pack(anchor='w',padx=24,pady=(20,4))
    status=tk.StringVar(value='正在核对两个账号的项目…')
    tk.Label(win,textvariable=status,font=(font,10),bg='#f5f7fa',fg='#466272').pack(anchor='w',padx=24,pady=(0,14))
    panel=tk.PanedWindow(win,orient='horizontal',bg='#e0e7ec',bd=0,sashwidth=5)
    panel.pack(fill='both',expand=True,padx=20,pady=(0,18))
    box=tk.Listbox(panel,exportselection=False,font=(font,10),bg='white',fg='#203647',bd=0,highlightthickness=0,selectbackground='#ccebe7',selectforeground='#105049',activestyle='none')
    panel.add(box,width=380,minsize=230)
    right=tk.Frame(panel,bg='white')
    panel.add(right,minsize=350)
    scroll=ttk.Scrollbar(right)
    scroll.pack(side='right',fill='y')
    body=tk.Text(right,wrap='char',font=(font,11),fg='#24394b',relief='flat',padx=22,pady=16,spacing2=5,spacing3=6,yscrollcommand=scroll.set,state='disabled')
    body.pack(fill='both',expand=True)
    scroll.configure(command=body.yview)
    body.tag_configure('who',font=(font,10,'bold'),foreground='#00766a')
    labels={}
    last=None
    def show(lines):
        nonlocal last
        if last==(choice,lines):return
        pos=body.yview()
        follow=not last or last[0]!=choice or pos[1]>.98
        last=(choice,lines)
        body.configure(state='normal')
        body.delete('1.0','end')
        for name,text in lines:
            body.insert('end',name+'\n','who')
            body.insert('end',text+'\n\n')
        body.configure(state='disabled')
        body.yview_moveto(1 if follow else pos[0])
    def select(_):
        global choice
        if box.curselection():
            choice=list(labels)[box.curselection()[0]]
            show([])
    box.bind('<<ListboxSelect>>',select)
    def update():
        global choice
        nonlocal labels
        while not events.empty():
            kind,x,y=events.get()
            if kind=='rows':
                if list(labels.items())!=list(x.items()):
                    labels=x
                    box.delete(0,'end')
                    for label in x.values():box.insert('end',label)
                    if choice not in x:
                        choice=y
                        show([])
                    if choice:box.selection_set(list(x).index(choice))
                status.set(f'{len(x)} 条聊天    ·    A / B 表示来源账号    ·    只读，显示近期已保存文字    ·    '+time.strftime('%H:%M:%S'))
            elif kind=='text' and x==choice:
                show(y or [('提示','近期未找到可显示的文字。')])
            elif kind=='error':
                status.set('暂时无法读取，正在重试    '+x)
                show([])
        win.after(120,update)
    if '--check' in sys.argv:
        win.update_idletasks()
        asyncio.run(run(True))
        win.destroy()
        return
    def worker():
        try:asyncio.run(run(False))
        except Exception as exc:events.put(('error',type(exc).__name__,None))
    t=threading.Thread(target=worker,daemon=True)
    t.start()
    update()
    win.mainloop()
    stop.set()
    t.join(4)
if __name__=='__main__':main()

